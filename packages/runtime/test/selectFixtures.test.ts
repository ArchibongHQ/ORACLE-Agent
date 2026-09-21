import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import type { FixtureJob } from "@oracle/engine";
import { queryParquetRows } from "@oracle/storage";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { _resetDailyStoreCache } from "../src/dailyStore.js";
import {
  computeH2hAggregate,
  findSportyBetEventId,
  loadSportyBetIndex,
  predictabilityScore,
  type SelectionCandidate,
  type SportyBetEventDetail,
  type SportyBetIndex,
  type SportyBetStats,
  scoreFixture,
  selectFixtures,
  sidecarKey,
} from "../src/selectFixtures.js";

// loadSportyBetIndex tries the Parquet daily lake (dailyStore.ts) before the
// JSON sidecar; dailyStore.ts's own queries are mocked here (mirrors
// dailyStore.test.ts) so the loadSportyBetIndex tests below don't depend on
// whatever real .tmp/oracle-daily lake state happens to exist on disk.
vi.mock("@oracle/storage", () => ({
  queryParquetRows: vi.fn(),
  escapeSqlLiteral: (s: string) => s.replace(/'/g, "''"),
}));

// Fixed clock: 2026-06-11 10:00 UTC
const NOW = new Date("2026-06-11T10:00:00Z");
const TODAY = "2026-06-11";

function job(
  home: string,
  away: string,
  league = "Premier League",
  kickoff = "2026-06-11T15:00:00Z"
): FixtureJob {
  return { home, away, league, kickoff };
}

function cand(j: FixtureJob, hasBulkOdds = false): SelectionCandidate {
  return { job: j, hasBulkOdds, llmEligible: false };
}

function index(
  events: Array<{ home: string; away: string; marketCount?: number }>
): SportyBetIndex {
  const withCounts = events.map((ev) => ({ ...ev, marketCount: ev.marketCount ?? 0 }));
  const byKey = new Map<string, number>();
  for (const ev of withCounts) {
    byKey.set(sidecarKey(ev.home, ev.away), ev.marketCount);
  }
  return { date: TODAY, byKey, detailByKey: new Map(), events: withCounts };
}

// ── helpers for predictabilityScore tests ──────────────────────────────────

function detail(overrides: Partial<SportyBetEventDetail> = {}): SportyBetEventDetail {
  return {
    eventId: "test",
    odds: null,
    stats: null,
    statscoverage: null,
    ...overrides,
  };
}

describe("predictabilityScore", () => {
  it("returns 30 (neutral) when detail is null or undefined", () => {
    expect(predictabilityScore(null, "Premier League")).toBe(30);
    expect(predictabilityScore(undefined, "Premier League")).toBe(30);
  });

  it("never returns NaN — degraded inputs produce a number", () => {
    const result = predictabilityScore(detail(), "Some League");
    expect(typeof result).toBe("number");
    expect(Number.isNaN(result)).toBe(false);
  });

  it("big home favourite with high scoring and good form scores high (>60)", () => {
    const d = detail({
      odds: { "1x2": { home: 1.3, draw: 5.5, away: 12 }, dnb: { home: 1.15 } },
      stats: {
        xg: { home: { xgf: 2.3, xga: 0.5 }, away: { xgf: 0.6, xga: 2.0 } },
        goals: {
          home: { avg_scored: 2.2, avg_conceded: 0.6 },
          away: { avg_scored: 0.7, avg_conceded: 2.0 },
        },
        form: { home: { w: 4, d: 1, l: 0 }, away: { w: 0, d: 1, l: 4 } },
      },
      statscoverage: { leaguetable: true, formtable: true, headtohead: false },
    });
    expect(predictabilityScore(d, "Premier League")).toBeGreaterThan(60);
  });

  it("evenly-matched low-scoring teams score below 30", () => {
    const d = detail({
      odds: { "1x2": { home: 2.0, draw: 3.2, away: 3.8 } },
      stats: {
        xg: { home: { xgf: 1.0, xga: 1.0 }, away: { xgf: 1.0, xga: 1.0 } },
        goals: {
          home: { avg_scored: 1.0, avg_conceded: 1.0 },
          away: { avg_scored: 1.0, avg_conceded: 1.0 },
        },
        form: { home: { w: 2, d: 1, l: 2 }, away: { w: 2, d: 1, l: 2 } },
      },
      statscoverage: { leaguetable: true, formtable: true, headtohead: true },
    });
    expect(predictabilityScore(d, "Serie A")).toBeLessThan(30);
  });

  it("1X2 component is zero when best implied prob is below 70%", () => {
    // home 1x2 = 2.0 → implied 50%; away = 3.5 → ~29%
    const withWeak = detail({ odds: { "1x2": { home: 2.0, draw: 3.2, away: 3.5 } } });
    const withoutOdds = detail({ odds: null });
    // Both should produce same 1X2 contribution (0) — i.e. same score
    expect(predictabilityScore(withWeak, "La Liga")).toBe(
      predictabilityScore(withoutOdds, "La Liga")
    );
  });

  it("cup/friendly/trophy league name applies a soft penalty (score decreases)", () => {
    const d = detail({
      stats: {
        xg: { home: { xgf: 1.5, xga: 0.8 }, away: { xgf: 0.8, xga: 1.5 } },
        goals: {
          home: { avg_scored: 1.5, avg_conceded: 0.8 },
          away: { avg_scored: 0.8, avg_conceded: 1.5 },
        },
        form: { home: { w: 3, d: 1, l: 1 }, away: { w: 1, d: 1, l: 3 } },
      },
      statscoverage: { leaguetable: true, formtable: true, headtohead: false },
    });
    expect(predictabilityScore(d, "FA Cup")).toBeLessThan(predictabilityScore(d, "Premier League"));
  });

  it("low-data fixture (no stats, coverage all false) gets a soft penalty", () => {
    const withData = detail({
      stats: {
        goals: {
          home: { avg_scored: 1.8, avg_conceded: 1.0 },
          away: { avg_scored: 1.0, avg_conceded: 1.8 },
        },
      },
      statscoverage: { leaguetable: true, formtable: true, headtohead: false },
    });
    const noData = detail({
      stats: null,
      statscoverage: { leaguetable: false, formtable: false, headtohead: false },
    });
    expect(predictabilityScore(noData, "Obscure League")).toBeLessThan(
      predictabilityScore(withData, "Obscure League")
    );
  });

  it("one-sided H2H history with enough sample raises the score", () => {
    const dominant = detail({ stats: { h2h: { total: 4, home_wins: 4, away_wins: 0, draws: 0 } } });
    const even = detail({ stats: { h2h: { total: 4, home_wins: 2, away_wins: 2, draws: 0 } } });
    expect(predictabilityScore(dominant, "Premier League")).toBeGreaterThan(
      predictabilityScore(even, "Premier League")
    );
  });

  it("H2H with fewer than 3 meetings does not contribute (sample too thin)", () => {
    const thin = detail({ stats: { h2h: { total: 2, home_wins: 2, away_wins: 0, draws: 0 } } });
    const none = detail({ stats: null });
    expect(predictabilityScore(thin, "Premier League")).toBe(
      predictabilityScore(none, "Premier League")
    );
  });

  it("H2H with enough sample counts as 'has data' even with no other stats (no low-data penalty)", () => {
    const h2hOnly = detail({
      stats: { h2h: { total: 5, home_wins: 4, away_wins: 1, draws: 0 } },
      statscoverage: { leaguetable: false, formtable: false, headtohead: true },
    });
    const trulyNoData = detail({
      stats: null,
      statscoverage: { leaguetable: false, formtable: false, headtohead: false },
    });
    expect(predictabilityScore(h2hOnly, "Premier League")).toBeGreaterThan(
      predictabilityScore(trulyNoData, "Premier League")
    );
  });

  it("a large standings points-per-game gap raises the score", () => {
    const wideGap = detail({
      stats: {
        standings: {
          home: { pos: 1, points: 50, played: 20, gf: 50, ga: 10 },
          away: { pos: 19, points: 8, played: 20, gf: 10, ga: 50 },
        },
      },
    });
    const narrowGap = detail({
      stats: {
        standings: {
          home: { pos: 9, points: 28, played: 20, gf: 25, ga: 24 },
          away: { pos: 10, points: 27, played: 20, gf: 24, ga: 25 },
        },
      },
    });
    expect(predictabilityScore(wideGap, "Premier League")).toBeGreaterThan(
      predictabilityScore(narrowGap, "Premier League")
    );
  });

  it("standings component is zero when either team has no matches played", () => {
    const noPlayed = detail({
      stats: {
        standings: {
          home: { pos: 1, points: 0, played: 0 },
          away: { pos: 2, points: 0, played: 0 },
        },
      },
    });
    const none = detail({ stats: null });
    expect(predictabilityScore(noPlayed, "Premier League")).toBe(
      predictabilityScore(none, "Premier League")
    );
  });

  it("result is always in the 0–100 range", () => {
    // Extreme values shouldn't escape the 0–100 clamp
    const extreme = detail({
      odds: { dnb: { home: 1.01 } },
      stats: {
        xg: { home: { xgf: 5.0, xga: 0.1 }, away: { xgf: 0.1, xga: 5.0 } },
        form: { home: { w: 5, d: 0, l: 0 }, away: { w: 0, d: 0, l: 5 } },
      },
      statscoverage: { leaguetable: true, formtable: true },
    });
    const score = predictabilityScore(extreme, "Premier League");
    expect(score).toBeGreaterThanOrEqual(0);
    expect(score).toBeLessThanOrEqual(100);
  });
});

describe("scoreFixture", () => {
  it("scores a priority-league fixture with no detail above a pure neutral baseline", () => {
    const c = cand(job("A", "B", "Premier League", "2026-06-11T10:30:00Z"));
    // neutral predictability (18) + priority (15) = 33 (no odds, no depth, <2h window)
    expect(scoreFixture(c, 0, NOW)).toBeCloseTo(33, 0);
  });

  it("a strong non-priority favourite now outranks a priority-league coin-flip", () => {
    // Big favourite with strong stats → high predictability, no priority league
    const favourite: SelectionCandidate = {
      job: job("Strong", "Weak", "Obscure League", "2026-06-11T15:00:00Z"),
      hasBulkOdds: false,
      llmEligible: false,
      sportyBetDetail: {
        eventId: "1",
        odds: { "1x2": { home: 1.3, draw: 5, away: 11 }, dnb: { home: 1.15 } },
        stats: {
          xg: { home: { xgf: 2.2, xga: 0.6 }, away: { xgf: 0.7, xga: 1.9 } },
          goals: {
            home: { avg_scored: 2.1, avg_conceded: 0.7 },
            away: { avg_scored: 0.8, avg_conceded: 1.8 },
          },
          form: { home: { w: 4, d: 1, l: 0 }, away: { w: 0, d: 1, l: 4 } },
        },
        statscoverage: { leaguetable: true, formtable: true, headtohead: false },
      },
    };
    const priorityCoinFlip = cand(job("A", "B", "Premier League", "2026-06-11T10:30:00Z"), false);
    expect(scoreFixture(favourite, 0, NOW)).toBeGreaterThan(scoreFixture(priorityCoinFlip, 0, NOW));
  });

  it("weights bulk odds (+30) above kickoff window + market depth combined", () => {
    const withOdds = cand(job("A", "B", "Obscure", "2026-06-11T10:30:00Z"), true);
    const without = cand(job("C", "D", "Obscure", "2026-06-11T15:00:00Z"), false);
    // 30 (odds) vs 10 (≥2h) + 10 (depth capped at 40) — both have same predictability
    expect(scoreFixture(withOdds, 0, NOW)).toBeGreaterThan(scoreFixture(without, 80, NOW));
  });

  it("grades the kickoff window: ≥2h +10, 1–2h +5, <1h +0", () => {
    // Use same league+detail for all to isolate the window component
    const base = (ko: string) => scoreFixture(cand(job("A", "B", "Obscure", ko)), 0, NOW);
    const ref = base("2026-06-11T10:20:00Z"); // <1h → +0
    expect(base("2026-06-11T13:00:00Z") - ref).toBe(10);
    expect(base("2026-06-11T11:30:00Z") - ref).toBe(5);
    expect(base("2026-06-11T10:20:00Z") - ref).toBe(0);
    expect(base("2026-06-11T12:00:00Z") - ref).toBe(10);
    expect(base("2026-06-11T11:00:00Z") - ref).toBe(5);
  });

  it("caps market depth at 40 markets for the full +10", () => {
    const c = cand(job("A", "B", "Obscure", "2026-06-11T10:20:00Z"));
    expect(scoreFixture(c, 40, NOW) - scoreFixture(c, 0, NOW)).toBe(10);
    expect(scoreFixture(c, 80, NOW)).toBe(scoreFixture(c, 40, NOW));
  });
});

describe("selectFixtures", () => {
  it("drops fixtures not kicking off today and those already started", () => {
    const pool = [
      cand(job("A", "B", "Obscure", "2026-06-11T15:00:00Z")), // keep
      cand(job("C", "D", "Obscure", "2026-06-12T15:00:00Z")), // tomorrow
      cand(job("E", "F", "Obscure", "2026-06-11T09:00:00Z")), // already started
      cand(job("G", "H", "Obscure", "garbage-kickoff")), // unparseable
    ];
    const { selected, stats } = selectFixtures(pool, { cap: 50, sportyBet: null, now: NOW });
    expect(selected.map((c) => c.job.home)).toEqual(["A"]);
    expect(stats.pool).toBe(4);
    expect(stats.today).toBe(1);
  });

  it("returns top-cap fixtures all llmEligible=true, excludes remainder", () => {
    const pool = [
      cand(job("Low", "X", "Obscure"), false),
      cand(job("High", "Y", "Premier League"), true),
      cand(job("Mid", "Z", "Obscure"), true),
    ];
    const { selected } = selectFixtures(pool, { cap: 2, sportyBet: null, now: NOW });
    // cap=2: only top-2 by score returned; all returned are llmEligible=true
    expect(selected).toHaveLength(2);
    expect(selected.every((c) => c.llmEligible)).toBe(true);
    // Top-2 scorers should be returned (High has bulk odds boost, Mid is next)
    const homes = selected.map((c) => c.job.home);
    expect(homes).toContain("High");
    expect(homes).toContain("Mid");
    // Lowest scorer not returned
    expect(homes).not.toContain("Low");
  });

  it("returns the whole pool when smaller than the cap", () => {
    const pool = [cand(job("A", "B")), cand(job("C", "D"))];
    const { selected } = selectFixtures(pool, { cap: 50, sportyBet: null, now: NOW });
    expect(selected).toHaveLength(2);
  });

  it("cap=0 returns zero fixtures (slice(0,0) = empty)", () => {
    const pool = [cand(job("A", "B"))];
    const { selected } = selectFixtures(pool, { cap: 0, sportyBet: null, now: NOW });
    expect(selected).toHaveLength(0);
  });

  it("keeps an offset-bearing kickoff that lands on today in UTC", () => {
    // 00:30+02:00 on the 12th = 22:30Z on the 11th
    const pool = [cand(job("A", "B", "Obscure", "2026-06-12T00:30:00+02:00"))];
    const { selected } = selectFixtures(pool, { cap: 50, sportyBet: null, now: NOW });
    expect(selected).toHaveLength(1);
  });

  it("breaks score ties deterministically by kickoff then home name", () => {
    const pool = [
      cand(job("Zeta", "X", "Premier League", "2026-06-11T15:00:00Z")),
      cand(job("Alpha", "Y", "Premier League", "2026-06-11T15:00:00Z")),
      cand(job("Early", "Z", "Premier League", "2026-06-11T14:00:00Z")),
    ];
    const { selected } = selectFixtures(pool, { cap: 3, sportyBet: null, now: NOW });
    expect(selected.map((c) => c.job.home)).toEqual(["Early", "Alpha", "Zeta"]);
  });

  it("collapses near-duplicate fixtures (name variants, same day) keeping the highest scorer", () => {
    const pool = [
      cand(job("Ilves", "Jaro", "Veikkausliiga", "2026-06-11T15:00:00Z"), true), // higher score (bulk odds)
      cand(job("Tampereen Ilves", "FF Jaro", "Veikkausliiga", "2026-06-11T15:00:00Z"), false),
    ];
    const { selected, stats } = selectFixtures(pool, { cap: 50, sportyBet: null, now: NOW });
    expect(selected).toHaveLength(1);
    expect(selected[0]?.job.home).toBe("Ilves");
    expect(stats.deduped).toBe(1);
  });

  it("does not collapse genuinely distinct fixtures that share no name overlap", () => {
    const pool = [
      cand(job("Ilves", "Jaro", "Veikkausliiga")),
      cand(job("Arsenal", "Chelsea", "Premier League")),
    ];
    const { selected, stats } = selectFixtures(pool, { cap: 50, sportyBet: null, now: NOW });
    expect(selected).toHaveLength(2);
    expect(stats.deduped).toBe(0);
  });

  it("keeps only SportyBet-listed fixtures when the index is present", () => {
    const idx = index([{ home: "Arsenal FC", away: "Chelsea FC", marketCount: 30 }]);
    const pool = [
      cand(job("Arsenal", "Chelsea")), // exact normTeam hit
      cand(job("Liverpool", "Everton")), // not listed
    ];
    const { selected, stats } = selectFixtures(pool, { cap: 50, sportyBet: idx, now: NOW });
    expect(selected.map((c) => c.job.home)).toEqual(["Arsenal"]);
    expect(stats.sportyBet).toBe(1);
    expect(stats.failOpen).toBe(false);
  });

  it("falls back to namesMatch when the exact key misses", () => {
    const idx = index([{ home: "Bayern", away: "Dortmund", marketCount: 12 }]);
    const pool = [cand(job("Bayern Munich", "Borussia Dortmund"))];
    const { selected } = selectFixtures(pool, { cap: 50, sportyBet: idx, now: NOW });
    expect(selected).toHaveLength(1);
  });

  it("hits the byKey fast path without the namesMatch fallback", () => {
    const idx: SportyBetIndex = {
      date: TODAY,
      byKey: new Map([[sidecarKey("Arsenal FC", "Chelsea FC"), 30]]),
      detailByKey: new Map(),
      events: [], // fallback disabled — a key miss cannot be rescued
    };
    const { selected } = selectFixtures([cand(job("Arsenal", "Chelsea"))], {
      cap: 50,
      sportyBet: idx,
      now: NOW,
    });
    expect(selected).toHaveLength(1);
  });

  it("counts gated-out fixtures that already had bulk odds", () => {
    const idx = index([{ home: "Arsenal", away: "Chelsea" }]);
    const pool = [
      cand(job("Arsenal", "Chelsea"), true),
      cand(job("Wolverhampton Wanderers", "Newcastle"), true), // not listed → dropped
    ];
    const { stats } = selectFixtures(pool, { cap: 50, sportyBet: idx, now: NOW });
    expect(stats.droppedBulkOdds).toBe(1);
  });

  it("fails open when the index is null or has no events", () => {
    const pool = [cand(job("A", "B", "Obscure"))];
    const nullRes = selectFixtures(pool, { cap: 50, sportyBet: null, now: NOW });
    expect(nullRes.selected).toHaveLength(1);
    expect(nullRes.stats.failOpen).toBe(true);

    const emptyRes = selectFixtures(pool, {
      cap: 50,
      sportyBet: { date: TODAY, byKey: new Map(), detailByKey: new Map(), events: [] },
      now: NOW,
    });
    expect(emptyRes.selected).toHaveLength(1);
    expect(emptyRes.stats.failOpen).toBe(true);
  });

  it("reports bulkOdds, priority, analyzed, and llmRouted counts in stats", () => {
    const pool = [
      cand(job("A", "B", "Premier League"), true),
      cand(job("C", "D", "Obscure"), false),
    ];
    const { stats } = selectFixtures(pool, { cap: 1, sportyBet: null, now: NOW });
    // cap=1: only top-1 fixture returned; all returned are llmEligible=true
    expect(stats.selected).toBe(1);
    expect(stats.analyzed).toBe(1);
    expect(stats.bulkOdds).toBe(1); // A has bulk odds
    expect(stats.priority).toBe(1); // Premier League = priority
    expect(stats.llmRouted).toBe(1); // all returned are llmEligible
  });
});

describe("loadSportyBetIndex", () => {
  let dir: string;

  beforeEach(async () => {
    dir = await mkdtemp(join(tmpdir(), "oracle-select-"));
    // Default: lake unavailable (mirrors a missing Parquet partition), so
    // every pre-existing test below keeps exercising the JSON-sidecar path
    // exactly as before — only the regression test overrides this per-call.
    vi.mocked(queryParquetRows).mockReset();
    vi.mocked(queryParquetRows).mockResolvedValue(null);
  });

  afterEach(async () => {
    await rm(dir, { recursive: true, force: true });
    _resetDailyStoreCache();
  });

  it("returns null for a missing file", async () => {
    expect(await loadSportyBetIndex(TODAY, join(dir, "nope.json"))).toBeNull();
  });

  it("returns null for corrupt JSON", async () => {
    const p = join(dir, "sidecar.json");
    await writeFile(p, "{not json", "utf8");
    expect(await loadSportyBetIndex(TODAY, p)).toBeNull();
  });

  it("returns null for a stale date", async () => {
    const p = join(dir, "sidecar.json");
    await writeFile(p, JSON.stringify({ date: "2026-06-10", events: [] }), "utf8");
    expect(await loadSportyBetIndex(TODAY, p)).toBeNull();
  });

  it("indexes events by normalised team key with market counts", async () => {
    const p = join(dir, "sidecar.json");
    await writeFile(
      p,
      JSON.stringify({
        date: TODAY,
        scraped_at: "2026-06-11T08:00:00Z",
        events: [
          { home: "Arsenal FC", away: "Chelsea FC", marketCount: 27 },
          { home: "", away: "Broken", marketCount: 5 }, // malformed — skipped
          { home: 7, away: "Bad Types" }, // non-string — skipped, must not throw
          { home: "Lyon", away: "Lille", marketCount: "12" }, // non-numeric count → 0
        ],
      }),
      "utf8"
    );
    const idx = await loadSportyBetIndex(TODAY, p);
    expect(idx).not.toBeNull();
    expect(idx?.byKey.size).toBe(2);
    expect(idx?.byKey.get("arsenal|chelsea")).toBe(27);
    expect(idx?.byKey.get(sidecarKey("Lyon", "Lille"))).toBe(0); // string count coerced to 0
    expect(idx?.events).toHaveLength(2);
  });

  it("merges the top-level availability block into stats.availability (PR-6, §8.2)", async () => {
    const p = join(dir, "sidecar.json");
    await writeFile(
      p,
      JSON.stringify({
        date: TODAY,
        events: [
          {
            home: "Arsenal FC",
            away: "Chelsea FC",
            marketCount: 27,
            eventId: "ev1",
            stats: { goals: { home: { avg_scored: 1.5 } } },
            availability: {
              home: { idx: 0.72, keyPlayerPresent: 0 },
              away: { idx: 0.95 },
            },
          },
        ],
      }),
      "utf8"
    );
    const idx = await loadSportyBetIndex(TODAY, p);
    const detail = idx?.detailByKey.get(sidecarKey("Arsenal FC", "Chelsea FC"));
    expect(detail?.stats?.availability?.home).toEqual({ idx: 0.72, keyPlayerPresent: 0 });
    expect(detail?.stats?.availability?.away).toEqual({ idx: 0.95 });
    // Pre-existing stats fields survive the merge untouched.
    expect(detail?.stats?.goals?.home?.avg_scored).toBe(1.5);
  });

  it("omits stats.availability entirely when the top-level block is absent", async () => {
    const p = join(dir, "sidecar.json");
    await writeFile(
      p,
      JSON.stringify({
        date: TODAY,
        events: [
          {
            home: "Arsenal FC",
            away: "Chelsea FC",
            marketCount: 27,
            eventId: "ev1",
            stats: { goals: { home: { avg_scored: 1.5 } } },
          },
        ],
      }),
      "utf8"
    );
    const idx = await loadSportyBetIndex(TODAY, p);
    const detail = idx?.detailByKey.get(sidecarKey("Arsenal FC", "Chelsea FC"));
    expect(detail?.stats?.availability).toBeUndefined();
  });

  it("merges the top-level weather block into stats.weather (PR-18)", async () => {
    const p = join(dir, "sidecar.json");
    await writeFile(
      p,
      JSON.stringify({
        date: TODAY,
        events: [
          {
            home: "Arsenal FC",
            away: "Chelsea FC",
            marketCount: 27,
            eventId: "ev1",
            stats: { goals: { home: { avg_scored: 1.5 } } },
            weather: { tempC: 8.5, precipMm: 6.2, windKph: 52.0, isAdverse: true },
          },
        ],
      }),
      "utf8"
    );
    const idx = await loadSportyBetIndex(TODAY, p);
    const detail = idx?.detailByKey.get(sidecarKey("Arsenal FC", "Chelsea FC"));
    expect(detail?.stats?.weather).toEqual({
      tempC: 8.5,
      precipMm: 6.2,
      windKph: 52.0,
      isAdverse: true,
    });
    // Pre-existing stats fields survive the merge untouched.
    expect(detail?.stats?.goals?.home?.avg_scored).toBe(1.5);
  });

  it("omits stats.weather entirely when the top-level block is absent", async () => {
    const p = join(dir, "sidecar.json");
    await writeFile(
      p,
      JSON.stringify({
        date: TODAY,
        events: [
          {
            home: "Arsenal FC",
            away: "Chelsea FC",
            marketCount: 27,
            eventId: "ev1",
            stats: { goals: { home: { avg_scored: 1.5 } } },
          },
        ],
      }),
      "utf8"
    );
    const idx = await loadSportyBetIndex(TODAY, p);
    const detail = idx?.detailByKey.get(sidecarKey("Arsenal FC", "Chelsea FC"));
    expect(detail?.stats?.weather).toBeUndefined();
  });

  it("merges the top-level liveInjuries block into stats.liveInjuries", async () => {
    const p = join(dir, "sidecar.json");
    await writeFile(
      p,
      JSON.stringify({
        date: TODAY,
        events: [
          {
            home: "Arsenal FC",
            away: "Chelsea FC",
            marketCount: 27,
            eventId: "ev1",
            stats: { goals: { home: { avg_scored: 1.5 } } },
            liveInjuries: {
              home: {
                count: 1,
                players: [
                  { name: "Bukayo Saka", type: "Missing Fixture", reason: "Hamstring Injury" },
                ],
              },
              away: { count: 0, players: [] },
            },
          },
        ],
      }),
      "utf8"
    );
    const idx = await loadSportyBetIndex(TODAY, p);
    const detail = idx?.detailByKey.get(sidecarKey("Arsenal FC", "Chelsea FC"));
    expect(detail?.stats?.liveInjuries?.home).toEqual({
      count: 1,
      players: [{ name: "Bukayo Saka", type: "Missing Fixture", reason: "Hamstring Injury" }],
    });
    expect(detail?.stats?.liveInjuries?.away).toEqual({ count: 0, players: [] });
    // Pre-existing stats fields survive the merge untouched.
    expect(detail?.stats?.goals?.home?.avg_scored).toBe(1.5);
  });

  it("omits stats.liveInjuries entirely when the top-level block is absent", async () => {
    const p = join(dir, "sidecar.json");
    await writeFile(
      p,
      JSON.stringify({
        date: TODAY,
        events: [
          {
            home: "Arsenal FC",
            away: "Chelsea FC",
            marketCount: 27,
            eventId: "ev1",
            stats: { goals: { home: { avg_scored: 1.5 } } },
          },
        ],
      }),
      "utf8"
    );
    const idx = await loadSportyBetIndex(TODAY, p);
    const detail = idx?.detailByKey.get(sidecarKey("Arsenal FC", "Chelsea FC"));
    expect(detail?.stats?.liveInjuries).toBeUndefined();
  });

  it("falls through to the JSON sidecar when the lake read is truthy-but-empty (regression: a 0-row partition must not shadow a good sidecar)", async () => {
    // Fixtures partition exists but has zero rows yet (e.g. the morning
    // SportyBet scrape hasn't landed) — queryParquetRows resolves [] (not
    // null) for the fixtures query, same as dailyStore.test.ts's "valid empty
    // index" case, so loadDailyFixtures returns a truthy SportyBetIndex with
    // events: []. Before the fix this empty index was returned directly,
    // shadowing a perfectly good JSON sidecar.
    vi.mocked(queryParquetRows).mockResolvedValueOnce([]);

    const p = join(dir, "sidecar.json");
    await writeFile(
      p,
      JSON.stringify({
        date: TODAY,
        events: [{ home: "Arsenal FC", away: "Chelsea FC", marketCount: 27 }],
      }),
      "utf8"
    );

    const idx = await loadSportyBetIndex(TODAY, p);
    expect(idx).not.toBeNull();
    expect(idx?.events).toHaveLength(1);
    expect(idx?.byKey.get(sidecarKey("Arsenal FC", "Chelsea FC"))).toBe(27);
  });

  it("returns the lake-derived index directly when the lake has real fixtures, without falling through to the JSON sidecar", async () => {
    vi.mocked(queryParquetRows)
      .mockResolvedValueOnce([
        {
          event_id: "sr:match:1",
          home: "Arsenal FC",
          away: "Chelsea FC",
          league: null,
          league_id: null,
          kickoff_utc: null,
          market_count: 42,
        },
      ])
      .mockResolvedValueOnce([]) // odds
      .mockResolvedValueOnce([]); // stats

    // A JSON sidecar with a DIFFERENT market count for the same fixture is on
    // disk too — if the lake branch's events.length > 0 check regresses to
    // always falling through, this test would see 999 instead of 42.
    const p = join(dir, "sidecar.json");
    await writeFile(
      p,
      JSON.stringify({
        date: TODAY,
        events: [{ home: "Arsenal FC", away: "Chelsea FC", marketCount: 999 }],
      }),
      "utf8"
    );

    const idx = await loadSportyBetIndex(TODAY, p);
    expect(idx).not.toBeNull();
    expect(idx?.byKey.get(sidecarKey("Arsenal FC", "Chelsea FC"))).toBe(42);
  });

  it("[2026-09-06 evening-run fix] appends sidecar-only fixtures the lake partition never contained (late-listing intake)", async () => {
    // Evening re-run scenario: the day's listing has shrunk to the remaining
    // fixtures — late-night games the 09:35 lake scrape never saw. Before the
    // fix the overlay only FILLED odds on existing lake rows, so sidecar-only
    // fixtures were silently dropped (live 09-06: 28 of 34 fresh fixtures
    // dropped → engine analyzed a dead morning slate → 1 viable pick).
    vi.mocked(queryParquetRows)
      .mockResolvedValueOnce([
        {
          event_id: "sr:match:1",
          home: "Arsenal FC",
          away: "Chelsea FC",
          league: null,
          league_id: null,
          kickoff_utc: null,
          market_count: 42,
        },
      ])
      .mockResolvedValueOnce([]) // odds
      .mockResolvedValueOnce([]); // stats

    const p = join(dir, "sidecar.json");
    await writeFile(
      p,
      JSON.stringify({
        date: TODAY,
        events: [
          {
            home: "Arsenal FC",
            away: "Chelsea FC",
            marketCount: 999,
            eventId: "sr:match:1",
            odds: { allMarkets: [{ id: "1", name: "Match Result" }] },
          },
          {
            // sidecar-only late fixture — must be APPENDED, not dropped
            home: "CF Cruz Azul",
            away: "Club Santos Laguna",
            marketCount: 187,
            eventId: "sr:match:99",
            kickoff_utc: `${TODAY}T03:00:00Z`,
            league: "Liga MX",
          },
        ],
      }),
      "utf8"
    );

    const idx = await loadSportyBetIndex(TODAY, p);
    expect(idx).not.toBeNull();
    // lake fixture survives with lake marketCount (overlay doesn't overwrite it)
    expect(idx?.byKey.get(sidecarKey("Arsenal FC", "Chelsea FC"))).toBe(42);
    // sidecar-only fixture appended with its sidecarKey + detail
    const cruzKey = sidecarKey("CF Cruz Azul", "Club Santos Laguna");
    expect(idx?.byKey.get(cruzKey)).toBe(187);
    expect(
      idx?.events.some((e) => e.home === "CF Cruz Azul" && e.away === "Club Santos Laguna")
    ).toBe(true);
    expect(idx?.detailByKey.get(cruzKey)?.eventId).toBe("sr:match:99");
    expect(idx?.events).toHaveLength(2);
  });

  it("[2026-09-21 nothing-omitted fix] overlays the FULL sidecar detail onto lake events — nested odds families (combo/half), enrichment blocks and statscoverage the tidy tables structurally drop", async () => {
    // The lake's odds table only holds flat {side: price} rows, so a fixture's
    // combo (nested per-combo sub-objects) and half (win_either_half tree)
    // prices vanish in the round trip (live 09-21: 68 fixtures' half prices
    // and 28 fixtures' combo prices absent from the delivered report), and the
    // xg/availability enrichment lives only in the sidecar's top-level fields.
    // The overlay must restore the sidecar's whole detail so the rendered
    // "Raw scrape JSON (full payload, nothing omitted)" dump honors its label
    // on the lake tier too.
    vi.mocked(queryParquetRows)
      .mockResolvedValueOnce([
        {
          event_id: "sr:match:1",
          home: "Arsenal FC",
          away: "Chelsea FC",
          league: null,
          league_id: null,
          kickoff_utc: null,
          market_count: 42,
        },
      ])
      .mockResolvedValueOnce([
        // tidy odds rows: only the flat 1x2 family survived the flatten
        { event_id: "sr:match:1", market: "1x2", side: "home", price: 2.0, overround: null },
        { event_id: "sr:match:1", market: "1x2", side: "draw", price: 3.4, overround: null },
      ])
      .mockResolvedValueOnce([
        // one stats subtab survived
        { event_id: "sr:match:1", subtab: "form", payload_json: '{"home":{"last5":"WWWWW"}}' },
      ]);

    const sidecarOdds = {
      "1x2": { home: 2.0, draw: 3.4, away: 3.6 },
      btts: { yes: 1.85, no: 1.95 },
      // nested bodies the tidy odds table structurally cannot hold
      combo: { "1x2_btts": { home_yes: "2.55", home_no: "1.97" } },
      half: { win_either_half: { home: { yes: 1.12, no: 4.9 } } },
      allMarkets: [{ id: "1", name: "Match Result" }],
    };
    const sidecarStats = { form: { home: { last5: "WWWWW" } } };
    const p = join(dir, "sidecar.json");
    await writeFile(
      p,
      JSON.stringify({
        date: TODAY,
        events: [
          {
            home: "Arsenal FC",
            away: "Chelsea FC",
            marketCount: 999,
            eventId: "sr:match:1",
            odds: sidecarOdds,
            stats: sidecarStats,
            statscoverage: { complexstat: true },
            xg: { home: { xgFor: 1.8 }, away: null },
            availability: { home: null, away: null },
          },
        ],
      }),
      "utf8"
    );

    const idx = await loadSportyBetIndex(TODAY, p);
    const det = idx?.detailByKey.get(sidecarKey("Arsenal FC", "Chelsea FC"));
    expect(det).toBeDefined();
    // odds restored WHOLESALE from the sidecar — nested families back, values
    // byte-identical to the fresher scrape
    expect(det?.odds).toEqual(sidecarOdds);
    // stats subtab restored from the sidecar
    expect(det?.stats?.form).toEqual(sidecarStats.form);
    // enrichment blocks merged onto stats, mirroring parseSidecarEvent — a
    // non-null block is stamped even when both sides inside it are null
    expect(det?.stats?.xg).toEqual({ home: { xgFor: 1.8 }, away: null });
    expect(det?.stats?.availability).toEqual({ home: null, away: null });
    expect(det?.statscoverage).toEqual({ complexstat: true });
  });
});

describe("findSportyBetEventId", () => {
  it("resolves the top-level eventId first (sidecar tier)", () => {
    const idx = index([{ home: "Arsenal FC", away: "Chelsea FC" }]);
    idx.events[0]!.eventId = "sr:match:1";
    idx.events[0]!.detail = {
      eventId: "sr:match:1",
      odds: null,
      stats: null,
      statscoverage: null,
    };
    expect(findSportyBetEventId(idx, "Arsenal FC", "Chelsea FC")).toBe("sr:match:1");
  });

  it("falls back to detail.eventId when the lake leaves the top-level field empty", () => {
    // [2026-09-21 sweep-miss fix] Regression pin: lake-built events carry the
    // id only in detail (dailyStore.ts buildDailyIndex) — the sweep's
    // resolution MUST NOT miss them or every due fixture's T-30m snapshot is
    // silently skipped ("none had a resolvable eventId" with candidates present).
    const idx = index([{ home: "7 De Abril RJ", away: "SE Paraty RJ" }]);
    idx.events[0]!.detail = {
      eventId: "sr:match:73063474",
      odds: null,
      stats: null,
      statscoverage: null,
    };
    expect(findSportyBetEventId(idx, "7 De Abril RJ", "SE Paraty RJ")).toBe("sr:match:73063474");
  });

  it("returns undefined when neither tier carries an id", () => {
    const idx = index([{ home: "Arsenal FC", away: "Chelsea FC" }]);
    expect(findSportyBetEventId(idx, "Arsenal FC", "Chelsea FC")).toBeUndefined();
  });
});

describe("computeH2hAggregate", () => {
  const statsWith = (
    matches: Array<{ home_goals?: number; away_goals?: number }>
  ): SportyBetStats => ({
    h2h: { total: matches.length, home_wins: 0, away_wins: 0, draws: 0, matches },
  });

  it("computes BTTS%/O1.5%/O2.5% from scored meetings", () => {
    // 3-1 (over1.5, over2.5, btts), 2-2 (over1.5, over2.5, btts), 1-0 (neither)
    const out = computeH2hAggregate(
      statsWith([
        { home_goals: 3, away_goals: 1 },
        { home_goals: 2, away_goals: 2 },
        { home_goals: 1, away_goals: 0 },
      ])
    );
    expect(out).not.toBeNull();
    expect(out?.total).toBe(3);
    expect(out?.btts_pct).toBeCloseTo(2 / 3, 2);
    expect(out?.over15_pct).toBeCloseTo(2 / 3, 2);
    expect(out?.over25_pct).toBeCloseTo(2 / 3, 2);
  });

  it("returns null under 3 scored meetings — too thin to call a trend", () => {
    const out = computeH2hAggregate(
      statsWith([
        { home_goals: 2, away_goals: 1 },
        { home_goals: 1, away_goals: 1 },
      ])
    );
    expect(out).toBeNull();
  });

  it("returns null when h2h/matches is absent", () => {
    expect(computeH2hAggregate(undefined)).toBeNull();
    expect(computeH2hAggregate(null)).toBeNull();
    expect(computeH2hAggregate({})).toBeNull();
  });

  it("skips unscored meetings (missing goals) but still counts scored ones", () => {
    const out = computeH2hAggregate(
      statsWith([
        { home_goals: 3, away_goals: 2 },
        { home_goals: 1, away_goals: 1 },
        { home_goals: 0, away_goals: 0 },
        {}, // unscored — must not count toward n or the percentages
      ])
    );
    expect(out?.total).toBe(3);
  });
});
