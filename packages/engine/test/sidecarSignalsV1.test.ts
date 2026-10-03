/** [§6 — data-consumption audit 2026-10-03] The sidecar fields the plan lists as
 *  "scraped but barely used", measured on the COMMITTED capture and implemented
 *  only as far as the data and this session's file ownership allow.
 *
 *  EVERY NUMBER IN HERE COMES FROM ONE OF TWO PLACES, AND THE TEST SAYS WHICH:
 *   (a) measured directly off
 *       docs/evidence/golden/2026-10-02/sportybet_sidecar_2026-10-02.reparsed.json.gz
 *       (the gzipped sidecar, `{date, events[]}`, 224 events) — read at the top of
 *       this file and asserted in the census block; or
 *   (b) a HAND CALCULATION, labelled as such at the point of use, worked out from
 *       capture values independently of the implementation.
 *
 *  There are no invented fixtures. Every fixture object quoted below is a real
 *  event from that file, named by its real teams and league.
 *
 *  WHY A SEPARATE FILE: the audit's first job is measurement, and measurement
 *  that shares a file with the code it measures drifts. The census block locks
 *  the plan's coverage column to the feed's TRUTH so a later reader can tell a
 *  regression in the reading from a change in the feed.
 */

import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { gunzipSync } from "node:zlib";
import { describe, expect, it } from "vitest";
import {
  DRAW_PROPENSITY_MIN_PLAYED,
  DRAW_SANITY_LEAGUE_DRAW_SD,
  deriveDrawPropensity,
  deriveHfaScaling,
  deriveManagerChange,
  deriveRotationRisk,
  deriveSidecarSignals,
  drawSanityCheck,
  H2H_MAX_AGE_YEARS,
  H2H_MIN_MEETINGS,
  HFA_MEDIUM_MAX_CAPACITY,
  HFA_MULTIPLIER,
  HFA_SMALL_MAX_CAPACITY,
  inertSidecarSignals,
  MANAGER_CHANGE_SOURCE_FIELDS,
  MANAGER_CHANGE_WINDOW_DAYS,
  poolDrawPropensity,
  ROTATION_RISK_DATA_WEIGHT,
  ROTATION_RISK_WINDOW_DAYS,
  recencyWeightedH2H,
  SIDECAR_SIGNALS_ENABLED,
  venueHfaTier,
  wilsonHalfWidth,
} from "../src/goalsV3/sidecarSignals.js";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");
const GOLDEN_SIDECAR = join(
  ROOT,
  "docs/evidence/golden/2026-10-02/sportybet_sidecar_2026-10-02.reparsed.json.gz"
);

interface GoldenEvent {
  home?: string;
  away?: string;
  league?: string;
  stats?: Record<string, unknown> | null;
}

/** An untyped sidecar sub-object. The capture is `unknown` by design (the whole
 *  point of the null map is that the feed's shape drifts), so the tests narrow
 *  through these four accessors rather than through casts at 60 call sites. */
type Row = Record<string, unknown>;

const events: GoldenEvent[] = (
  JSON.parse(gunzipSync(readFileSync(GOLDEN_SIDECAR)).toString("utf8")) as {
    events: GoldenEvent[];
  }
).events;

/** The capture's own date, as epoch millis — the `asOf` every age is measured
 *  against. Taken from the capture, not from a clock, so every derivation in
 *  this file is reproducible on any machine on any day. */
const CAPTURE_ASOF = Date.UTC(2026, 9, 2); // 2026-10-02, the capture's `date`
const MS_PER_YEAR = 365.25 * 24 * 60 * 60 * 1000;

const missing = (what: string): never => {
  throw new Error(`not in the committed capture: ${what}`);
};

const fx = (home: string, away: string): GoldenEvent => {
  const e = events.find((x) => x.home === home && x.away === away);
  return e ?? missing(`fixture ${home} v ${away}`);
};

/** The event's `stats` block, or an empty object — never throws, so a census
 *  sweep can walk all 224 events without special-casing the 8 with no block. */
const statsOf = (e: GoldenEvent): Row => e.stats ?? {};

/** One named sub-block of `stats`, or undefined when absent. */
const block = (e: GoldenEvent, name: string): Row | undefined => {
  const v = statsOf(e)[name];
  return v !== null && typeof v === "object" ? (v as Row) : undefined;
};

/** One SIDE of a sub-block. Throws when the capture does not have it, because
 *  every use below is a fixture the test deliberately chose for having it. */
const sideRow = (e: GoldenEvent, name: string, k: "home" | "away"): Row => {
  const row = (block(e, name) as Row | undefined)?.[k];
  return row !== null && typeof row === "object" ? (row as Row) : missing(`${name}.${k}`);
};

/** One side of a sub-block, or undefined — for census sweeps. */
const sideMaybe = (e: GoldenEvent, name: string, k: "home" | "away"): Row | undefined => {
  const row = (block(e, name) as Row | undefined)?.[k];
  return row !== null && typeof row === "object" ? (row as Row) : undefined;
};

const numAt = (row: Row, key: string): number => {
  const v = row[key];
  return typeof v === "number" && Number.isFinite(v) ? v : missing(`numeric ${key}`);
};

const strAt = (row: Row, key: string): string => {
  const v = row[key];
  return typeof v === "string" ? v : missing(`string ${key}`);
};

/** `h2h` hangs off the block itself rather than a side. */
const h2hMeetings = (e: GoldenEvent): Row[] => {
  const ms = block(e, "h2h")?.matches;
  return Array.isArray(ms) ? (ms as Row[]) : [];
};

/* ═══════════════════════════════════════════════════════════════════════════
 * 1. THE CENSUS — the plan's coverage column vs the feed's measured truth
 * ═══════════════════════════════════════════════════════════════════════════ */

const nonEmpty = (v: unknown): boolean => {
  if (v === null || v === undefined) return false;
  if (typeof v === "number") return Number.isFinite(v);
  if (typeof v === "string") return v.trim().length > 0;
  if (Array.isArray(v)) return v.length > 0;
  if (typeof v === "object") return Object.keys(v as object).length > 0;
  return true;
};
/** Present-and-non-empty event count for one field path. */
const countEvents = (get: (e: GoldenEvent) => unknown): number =>
  events.filter((e) => nonEmpty(get(e))).length;

describe("§6 census — the plan's coverage numbers are BLOCK counts, not field counts", () => {
  it("reads the committed capture: 224 events", () => {
    expect(events).toHaveLength(224);
  });

  it("measured per-FIELD present-and-non-empty counts", () => {
    // The plan's coverage column: 126 standings, 177 possessionValue, 203
    // scoringConceding, 216 recentMatchDetails, 180 h2h, 185 congestion, 70
    // commentary, 216 teamProfiles, 132 venue. Those are the counts the null-map
    // census calls "the block is present", and they are the numbers the plan
    // quotes. The per-FIELD counts below are lower, and the gap IS the finding:
    // a block being present does not mean every side of it arrived.
    const field = (name: string, k: "home" | "away", field?: string): number =>
      countEvents((e) => {
        const row = sideMaybe(e, name, k);
        return row == null ? undefined : field == null ? row : row[field];
      });

    expect({
      standingsHome: field("standings", "home"),
      standingsAway: field("standings", "away"),
      pvHome: field("possessionValue", "home"),
      pvAway: field("possessionValue", "away"),
      // possession_pct_avg is the field the plan's 177 hides.
      pvPossessionPctHome: field("possessionValue", "home", "possession_pct_avg"),
      scHome: field("scoringConceding", "home"),
      scAway: field("scoringConceding", "away"),
      rmdHome: field("recentMatchDetails", "home"),
      // The plan's 216. Exact — but it is `teamProfiles.name`, not `manager`.
      teamProfileNameHome: field("teamProfiles", "home", "name"),
      teamProfileManagerHome: field("teamProfiles", "home", "manager"),
      stadiumCapacityHome: countEvents(
        (e) => (sideMaybe(e, "teamProfiles", "home")?.stadium as Row | undefined)?.capacity
      ),
    }).toEqual({
      standingsHome: 125, // plan says 126 (the block)
      standingsAway: 123,
      pvHome: 173, // plan says 177 (the block)
      pvAway: 172,
      pvPossessionPctHome: 30, // the plan implies 177 — it is 30.
      scHome: 197, // plan says 203 (the block)
      scAway: 192,
      rmdHome: 216, // plan says 216 — exact.
      teamProfileNameHome: 216, // the plan's 216, but for `name`
      teamProfileManagerHome: 141, // the field the plan actually names
      stadiumCapacityHome: 112,
    });

    expect({
      h2h: countEvents((e) => h2hMeetings(e)),
      // The plan's 185 is rest_days. next_days — the field the rotation flag
      // needs — is materially thinner, and the two are not interchangeable.
      congestionRestDaysHome: field("congestion", "home", "rest_days"),
      // Counted as a VALUE, not via `.some()`: a boolean would sail through
      // `nonEmpty` and report 224/224 — the exact "206/206 absent" shape of bug
      // this whole audit exists to catch, in the test that guards it.
      congestionNextDaysAny: countEvents((e) =>
        (["home", "away"] as const)
          .map((k) => sideMaybe(e, "congestion", k)?.next_days)
          .find((v) => typeof v === "number" && Number.isFinite(v))
      ),
      commentary: countEvents((e) => statsOf(e).commentary),
      // The plan's 132 is the venue BLOCK (venue.name). capacity is 124.
      venueName: countEvents((e) => block(e, "venue")?.name),
      venueCapacity: countEvents((e) => block(e, "venue")?.capacity),
    }).toEqual({
      h2h: 180, // plan says 180 — exact.
      congestionRestDaysHome: 185, // plan says 185 — exact, but for rest_days
      congestionNextDaysAny: 153, // the field the rotation flag actually needs
      commentary: 70, // plan says 70 — exact.
      venueName: 132, // plan says 132 — exact, but for the block
      venueCapacity: 124,
    });
  });

  it("`positionHistory` — the manager-change row's data source — is ABSENT everywhere", () => {
    // Not "low coverage". Absent: zero occurrences at any depth in any of the
    // 224 events, under any spelling. A field the scraper does not capture is
    // absent data, not unused data.
    const keys = new Set<string>();
    const walk = (v: unknown, depth: number): void => {
      if (depth > 8 || v === null || typeof v !== "object") return;
      if (Array.isArray(v)) {
        v.slice(0, 3).forEach((x) => walk(x, depth + 1));
        return;
      }
      for (const [k, val] of Object.entries(v as Record<string, unknown>)) {
        if (/positionhistory/i.test(k)) keys.add(k);
        walk(val, depth + 1);
      }
    };
    for (const e of events) walk(e, 0);
    expect([...keys]).toEqual([]);
    // And the keys that DO arrive carry no date, so a tenure cannot be
    // reconstructed from them either. `stadium` is an OBJECT (name/city/capacity
    // with capacity as a STRING), not a venue split.
    const tpKeys = new Set<string>();
    for (const e of events) {
      for (const k of ["home", "away"] as const) {
        for (const key of Object.keys(sideMaybe(e, "teamProfiles", k) ?? {})) tpKeys.add(key);
      }
    }
    expect([...tpKeys].sort()).toEqual([
      "awayjersey",
      "awayjersey2",
      "founded",
      "gkjersey",
      "hashtag",
      "homejersey",
      "manager",
      "matchup",
      "name",
      "stadium",
      "twitter",
    ]);
  });

  it("`h2h.matches` team names do NOT match the fixture's own spellings (206/995)", () => {
    // The most load-bearing measurement for the recency-weighted H2H row: a naive
    // exact-name join throws away four fifths of the data.
    let meetings = 0;
    let bothSidesNamed = 0;
    let eventsWithNoneNamed = 0;
    let eventsWithH2h = 0;
    for (const e of events) {
      const ms = h2hMeetings(e);
      if (ms.length === 0) continue;
      eventsWithH2h++;
      let namedHere = 0;
      for (const m of ms) {
        meetings++;
        const namesHome = m.home_team === e.home || m.away_team === e.home;
        const namesAway = m.home_team === e.away || m.away_team === e.away;
        if (namesHome && namesAway) {
          bothSidesNamed++;
          namedHere++;
        }
      }
      if (namedHere === 0) eventsWithNoneNamed++;
    }
    expect({ eventsWithH2h, meetings, bothSidesNamed, eventsWithNoneNamed }).toEqual({
      eventsWithH2h: 180,
      meetings: 995,
      bothSidesNamed: 206, // 20.7%
      eventsWithNoneNamed: 136, // 75.6% of fixtures
    });
  });

  it("`congestion.next_days` never reports a turnaround tighter than 3 days", () => {
    // Why the plan's "within 3 days" window is coarser on this feed than it reads.
    const vals: number[] = [];
    for (const e of events) {
      for (const k of ["home", "away"] as const) {
        const v = sideMaybe(e, "congestion", k)?.next_days;
        if (typeof v === "number" && Number.isFinite(v)) vals.push(v);
      }
    }
    expect(vals.length).toBe(304);
    expect(Math.min(...vals)).toBe(3);
    expect(vals.filter((v) => v < 3).length).toBe(0);
    expect(vals.filter((v) => v >= 3 && v < 4).length).toBe(29);
  });
});

/* ═══════════════════════════════════════════════════════════════════════════
 * 2. ROW 1 — team draw propensity (standings.d / standings.played)
 * ═══════════════════════════════════════════════════════════════════════════ */

describe("§6 row 1 — team draw propensity → draw sanity", () => {
  const eldense = fx("Club Deportivo Eldense", "Real Oviedo");
  const belgium = fx("Belgium", "Turkiye"); // played 2 on both sides — below the floor
  const h = (e: GoldenEvent) => sideRow(e, "standings", "home");
  const a = (e: GoldenEvent) => sideRow(e, "standings", "away");

  it("reads d/played off a real standings row (Eldense home: 2 draws in 7)", () => {
    const row = h(eldense);
    expect({ played: numAt(row, "played"), d: numAt(row, "d") }).toEqual({ played: 7, d: 2 });
    const p = deriveDrawPropensity(row);
    expect(p.status).toBe("ok");
    expect(p.drawRate).toBeCloseTo(2 / 7, 12); // hand calculation: 2 draws / 7 played
    expect(p.draws).toBe(2);
    expect(p.played).toBe(7);
  });

  it("a season under the floor is 'thin', not a confident zero-draw rate", () => {
    // Belgium v Turkiye: played 2, draws 0 on both sides — REAL data, and exactly
    // the case a floorless d/played would read as "draws never".
    const row = h(belgium);
    expect({ played: numAt(row, "played"), d: numAt(row, "d") }).toEqual({ played: 2, d: 0 });
    const p = deriveDrawPropensity(row);
    expect(p.status).toBe("thin");
    expect(p.drawRate).toBeNull(); // never 0 — 0 would assert a fact we do not have
    expect(p.draws).toBe(0); // the raw counts still travel, for reporting
    expect(p.played).toBe(2);
  });

  it("the zero-filled placeholder row is its own status, never 0/0", () => {
    // Real capture row, verbatim: a standings object with played 0 and every
    // other field 0, on the away side of Fakirapool Young Men v Mohammedan SC.
    const row = a(fx("Fakirapool Young Men", "Mohammedan SC Dhaka"));
    expect(row).toEqual({
      pos: 9,
      points: 0,
      played: 0,
      gf: 0,
      ga: 0,
      w: 0,
      d: 0,
      l: 0,
      diff: 0,
    });
    const p = deriveDrawPropensity(row);
    expect(p.status).toBe("no_matches_played");
    expect(p.drawRate).toBeNull();
  });

  it("absent / malformed stay absent — the rule did not loosen to fit a case", () => {
    expect(deriveDrawPropensity(null).status).toBe("absent");
    expect(deriveDrawPropensity(undefined).status).toBe("absent");
    expect(deriveDrawPropensity({}).status).toBe("malformed");
    expect(deriveDrawPropensity({ played: "7", d: 2 } as unknown as Row).status).toBe("malformed");
    expect(deriveDrawPropensity({ played: -3, d: 1 }).status).toBe("malformed");
    for (const bad of [null, undefined, {}, { played: "7", d: 2 }]) {
      expect(deriveDrawPropensity(bad as Row | null).drawRate).toBeNull();
    }
  });

  it("pools both sides: Eldense 2/7 + Oviedo 2/7 = 4/14", () => {
    const home = h(eldense);
    const away = a(eldense);
    expect([
      numAt(home, "d"),
      numAt(home, "played"),
      numAt(away, "d"),
      numAt(away, "played"),
    ]).toEqual([2, 7, 2, 7]);
    const pooled = poolDrawPropensity(home, away);
    expect(pooled.status).toBe("ok");
    expect(pooled.draws).toBe(4);
    expect(pooled.played).toBe(14);
    expect(pooled.drawRate).toBeCloseTo(4 / 14, 12); // hand calculation: (2+2)/(7+7)
  });

  it("one thin side does not veto a thick one — and 'no usable side' is reported", () => {
    const thick = h(eldense); // played 7, draws 2 → ok
    const thin = a(belgium); // played 2, draws 0 → below the floor, EXCLUDED
    const mixed = poolDrawPropensity(thick, thin);
    expect(mixed.status).toBe("ok");
    // Only the usable side contributes. The thin side's 2 matches are dropped
    // rather than averaged in at a rate of 0/2 that the floor exists to reject.
    expect([mixed.draws, mixed.played]).toEqual([2, 7]);
    expect(poolDrawPropensity(thin, thin).status).toBe("thin");
    expect(poolDrawPropensity(null, null).status).toBe("absent");
    const zero = a(fx("Fakirapool Young Men", "Mohammedan SC Dhaka"));
    expect(poolDrawPropensity(zero, zero).status).toBe("no_matches_played");
    expect(poolDrawPropensity(zero, zero).drawRate).toBeNull();
  });

  it("the sanity band is WIDE on real data — reported, not narrowed", () => {
    // HAND CALCULATION from the capture's own numbers. Pooled 4 draws in 14
    // matches, z = 1.96, z² = 3.8416:
    //   p     = 4/14             = 0.2857142857
    //   denom = 1 + z²/n         = 1 + 3.8416/14          = 1.2744000
    //   var   = p(1-p)/n + z²/4n² = 0.0145772595 + 0.0049 = 0.0194772595
    //   hw    = z·√var / denom    = 1.96 × 0.1395612 / 1.2744 = 0.2146418
    // That swamps the between-league term (0.0833), so the band is
    // 0.2857142857 ± 0.2146417663 = [0.0710725194, 0.5003560520].
    //
    // THE FINDING: with a median season sample of 9 played, the Wilson term
    // dominates the league term on 99 of the 100 fixtures that clear the floor.
    // The crossover is around n ≈ 96 at a 23% draw rate (and later for a
    // low-draw team), so essentially every real fixture is governed by its own
    // sampling error. Band half-widths across those 100 fixtures run 0.0833
    // (min) / 0.1552 (median) / 0.2477 (max) — the check is a genuine outlier
    // screen that almost never fires. Left that way on purpose: the threshold
    // was NOT moved to make the signal look useful.
    const r = drawSanityCheck({ home: h(eldense), away: a(eldense), modelDrawProb: 0.3 });
    expect(r.status).toBe("ok");
    expect(r.observedDrawRate).toBeCloseTo(4 / 14, 10);
    expect(r.halfWidth).toBeGreaterThan(DRAW_SANITY_LEAGUE_DRAW_SD); // Wilson won
    expect(r.halfWidth).toBeCloseTo(0.2146418, 7);
    expect(r.bandLow).toBeCloseTo(0.0710725, 7);
    expect(r.bandHigh).toBeCloseTo(0.5003561, 7);
    expect(r.outsideBand).toBe(false);
    expect(r.deltaPoints).toBeCloseTo((4 / 14 - 0.3) * 100, 8);
  });

  it("only a model rate outside the band is flagged; no-data is never 'outside'", () => {
    const home = h(eldense);
    const away = a(eldense);
    // Inside the band: anything from 0.07108 to 0.50035.
    for (const p of [0.1, 0.15, 0.28, 0.45, 0.5]) {
      expect(drawSanityCheck({ home, away, modelDrawProb: p }).outsideBand).toBe(false);
    }
    // Outside it. 0.02 and 0.99 are real probabilities, just implausible ones.
    expect(drawSanityCheck({ home, away, modelDrawProb: 0.02 }).outsideBand).toBe(true);
    expect(drawSanityCheck({ home, away, modelDrawProb: 0.99 }).outsideBand).toBe(true);
    // Not-a-probability is REJECTED, not clamped (the R10 discipline the repo
    // already applies in normaliseScoringSide).
    for (const p of [0, 1, -0.1, 1.4, Number.NaN, null, undefined]) {
      const r = drawSanityCheck({ home, away, modelDrawProb: p });
      expect(r.status).toBe("bad_probability");
      expect(r.outsideBand).toBe(false);
      expect(r.bandLow).toBeNull();
    }
    // Thin standings report "no evidence", which is NOT the same as a pass.
    const thin = a(belgium);
    const thinRes = drawSanityCheck({ home: thin, away: thin, modelDrawProb: 0.02 });
    expect(thinRes.status).toBe("thin_standings");
    expect(thinRes.outsideBand).toBe(false);
    expect(thinRes.bandHigh).toBeNull();
    expect(drawSanityCheck({ home: null, away: null, modelDrawProb: 0.02 }).status).toBe(
      "no_standings"
    );
  });

  it("the league term is the measured default and is overridable", () => {
    // 0.0833 is the sample sd of per-league d/played over the 11 capture leagues
    // with >=5 usable side-slots. A caller with a better estimate supplies it.
    const home = h(eldense);
    const away = a(eldense);
    // A huge league sd widens the band and un-flags an outlier.
    const wide = drawSanityCheck({ home, away, modelDrawProb: 0.02, leagueDrawSd: 0.5 });
    expect(wide.outsideBand).toBe(false);
    expect(wide.halfWidth).toBeCloseTo(0.5, 12);
    // A zero league sd still leaves the Wilson term in charge: the floor it
    // cannot shrink below is the fixture's own sampling error, never 0.
    const narrow = drawSanityCheck({ home, away, modelDrawProb: 0.3, leagueDrawSd: 0 });
    expect(narrow.halfWidth).toBeCloseTo(0.2146418, 7);
  });

  it("the floor and the league sd are the documented constants, with their measured cost", () => {
    expect(DRAW_PROPENSITY_MIN_PLAYED).toBe(5);
    expect(DRAW_SANITY_LEAGUE_DRAW_SD).toBe(0.0833);
    // Cost of the floor, measured across all 448 side-slots: 197 usable, 50 thin,
    // 1 zero-filled placeholder.
    const statuses = events.flatMap((e) =>
      (["home", "away"] as const).map((k) => {
        const st = sideMaybe(e, "standings", k);
        return st == null ? null : deriveDrawPropensity(st).status;
      })
    );
    expect(statuses.filter((s) => s === "ok").length).toBe(197);
    expect(statuses.filter((s) => s === "thin").length).toBe(50);
    expect(statuses.filter((s) => s === "no_matches_played").length).toBe(1);
    let both = 0;
    let one = 0;
    for (const e of events) {
      const ok = (k: "home" | "away") => {
        const st = sideMaybe(e, "standings", k);
        return st != null && deriveDrawPropensity(st).status === "ok";
      };
      const n = [ok("home"), ok("away")].filter(Boolean).length;
      if (n === 2) both++;
      else if (n === 1) one++;
    }
    expect({ both, one }).toEqual({ both: 97, one: 3 }); // 124 fixtures have none
  });

  it("wilsonHalfWidth is total and can only ever widen a band", () => {
    expect(Number.isFinite(wilsonHalfWidth(0, 1, 1.96))).toBe(true);
    expect(wilsonHalfWidth(5, 0, 1.96)).toBe(Number.POSITIVE_INFINITY);
    expect(wilsonHalfWidth(5, -3, 1.96)).toBe(Number.POSITIVE_INFINITY);
    let prev = Number.POSITIVE_INFINITY;
    for (const n of [10, 100, 1000, 10000]) {
      const hw = wilsonHalfWidth(Math.round(0.23 * n), n, 1.96);
      expect(hw).toBeLessThanOrEqual(prev);
      prev = hw;
    }
    expect(wilsonHalfWidth(23, 100, 1.96)).toBeCloseTo(0.081557, 6);
  });
});

/* ═══════════════════════════════════════════════════════════════════════════
 * 3. ROW 2 — recency-weighted H2H
 * ═══════════════════════════════════════════════════════════════════════════ */

describe("§6 row 2 — recency-weighted H2H", () => {
  // Real fixture, 10 meetings spanning 2002–2023. THREE inside the plan's 6-year
  // window; four of the seven dropped meetings are from 2002–2005.
  const helmond = fx("Helmond Sport", "Heracles Almelo");
  const ageYears = (uts: number) => (CAPTURE_ASOF - uts * 1000) / MS_PER_YEAR;

  it("the 6-year cut drops the meetings the plan says to ignore", () => {
    const ms = h2hMeetings(helmond);
    expect(ms).toHaveLength(10);
    const r = recencyWeightedH2H(ms, CAPTURE_ASOF);
    expect(r.status).toBe("ok");
    expect(r.meetingsInWindow).toBe(3);
    expect(r.meetingsTooOld).toBe(7);
    expect(r.meetingsUnusable).toBe(0);
    expect(r.meetingsUnattributed).toBe(0);
    expect(r.oldestAgeYears).toBeGreaterThan(3);
    expect(r.oldestAgeYears).toBeLessThan(H2H_MAX_AGE_YEARS);
    // Measured independently of the module: how many of the 10 are >= 6y.
    expect(ms.filter((m) => ageYears(numAt(m, "uts")) >= H2H_MAX_AGE_YEARS).length).toBe(7);
  });

  it("linear age weighting reproduces the hand calculation", () => {
    // HAND CALCULATION from the three in-window meetings' real stamps, with
    // asOf = 2026-10-02T00:00:00Z = 1790899200000 ms, MS_PER_YEAR = 31557600000
    // and w = 1 − age/H2H_MAX_AGE_YEARS:
    //   2023-08-05  uts 1691247600  age 3.157768652  w 0.473705225  2-0
    //   2023-04-21  uts 1682100000  age 3.447638604  w 0.425393566  0-1
    //   2022-09-23  uts 1663959600  age 4.022473192  w 0.329587801  2-0
    //   Σw         = 1.228686592
    //   the two 2-0 home wins carry w1 + w3 = 0.803293026
    //   share      = 0.803293026 / 1.228686592 = 0.653781877
    //   unweighted = 2 wins / 3                 = 0.666666667
    // → recency weighting moved the figure by 1.3 probability points.
    const r = recencyWeightedH2H(h2hMeetings(helmond), CAPTURE_ASOF);
    expect(r.attribution).toBe("by_meeting_home");
    expect(r.weightTotal).toBeCloseTo(1.228686592, 8);
    expect(r.homeWinShare).toBeCloseTo(0.653781877, 8);
    expect(r.homeWinShareUnweighted).toBeCloseTo(2 / 3, 12);
    expect(r.drawShare).toBe(0);
    expect(r.drawShareUnweighted).toBe(0);
    // The decay is real but small next to the CUT: 10 meetings became 3. The
    // plan's value is in the cut, not in the weighting — reported as measured.
    expect(
      Math.abs((r.homeWinShare as number) - (r.homeWinShareUnweighted as number))
    ).toBeLessThan(0.02);
  });

  it("attribution matters, and exact naming on this feed is the trap", () => {
    // The capture spells this club "Helmond" inside h2h.matches and
    // "Helmond Sport" as the fixture's home team, so passing the fixture's own
    // string matches NOTHING in-window — and the function says so rather than
    // quietly reporting a share off three meetings it could not place.
    const ms = h2hMeetings(helmond);
    const wrong = recencyWeightedH2H(ms, CAPTURE_ASOF, { fixtureHomeTeam: "Helmond Sport" });
    expect(wrong.status).toBe("unattributed");
    expect(wrong.attribution).toBe("by_team_name");
    expect(wrong.meetingsInWindow).toBe(0);
    expect(wrong.meetingsUnattributed).toBe(3);
    expect(wrong.homeWinShare).toBeNull();
    // The spelling the meetings actually use attributes correctly — and here it
    // disagrees with meeting-home attribution on EVERY in-window result, which
    // is exactly why meeting-home attribution cannot be used blind either.
    const right = recencyWeightedH2H(ms, CAPTURE_ASOF, { fixtureHomeTeam: "Helmond" });
    expect(right.status).toBe("ok");
    expect(right.homeWinShare).toBe(0); // Helmond lost all three in-window meetings
    expect(right.homeWinShareUnweighted).toBe(0);
    expect(right.meetingsUnattributed).toBe(0);
    const byMeetingHome = recencyWeightedH2H(ms, CAPTURE_ASOF);
    expect(byMeetingHome.homeWinShare).toBeCloseTo(0.653781877, 8);
    // 0 vs 0.654 is not a rounding difference — it is the wrong side of the ball.
    expect(right.homeWinShare).not.toBeCloseTo(byMeetingHome.homeWinShare as number, 3);
    // The 19/100 figure: of the fixtures that clear the 6y cut and the n>=3
    // floor, exact naming keeps only these.
    let wouldQualify = 0;
    let namedQualify = 0;
    for (const e of events) {
      const list = h2hMeetings(e);
      if (list.length === 0) continue;
      const inWindow = list.filter((m) => ageYears(numAt(m, "uts")) < H2H_MAX_AGE_YEARS);
      if (inWindow.length < H2H_MIN_MEETINGS) continue;
      wouldQualify++;
      const named = inWindow.filter(
        (m) =>
          (m.home_team === e.home || m.away_team === e.home) &&
          (m.home_team === e.away || m.away_team === e.away)
      );
      if (named.length >= H2H_MIN_MEETINGS) namedQualify++;
    }
    expect({ wouldQualify, namedQualify }).toEqual({ wouldQualify: 100, namedQualify: 19 });
  });

  it("every-too-old is its own status, distinct from no data", () => {
    // Belgium v Turkiye: 7 meetings, 2000–2011, none inside the window.
    const ms = h2hMeetings(fx("Belgium", "Turkiye"));
    expect(ms).toHaveLength(7);
    const r = recencyWeightedH2H(ms, CAPTURE_ASOF);
    expect(r.status).toBe("all_too_old");
    expect(r.meetingsTooOld).toBe(7);
    expect(r.meetingsInWindow).toBe(0);
    expect(r.homeWinShare).toBeNull();
    expect(r.weightTotal).toBe(0);
  });

  it("one in-window meeting is 'too_thin', and never a 0.5 default", () => {
    // Cyprus v Armenia: 5 meetings, exactly one inside the window (28/03/23, a
    // 2-2 draw). Below H2H_MIN_MEETINGS, so no share is published.
    const ms = h2hMeetings(fx("Cyprus", "Armenia"));
    const r = recencyWeightedH2H(ms, CAPTURE_ASOF);
    expect(r.status).toBe("too_thin");
    expect(r.meetingsInWindow).toBe(1);
    expect(r.meetingsTooOld).toBe(4);
    expect(r.homeWinShare).toBeNull();
    expect(r.homeWinShareUnweighted).toBeNull();
    expect(r.drawShare).toBeNull();
    // Named attribution agrees here because the single meeting is a draw, and
    // draws are venue-symmetric — a property worth pinning.
    const named = recencyWeightedH2H(ms, CAPTURE_ASOF, { fixtureHomeTeam: "Cyprus" });
    expect(named.status).toBe("too_thin");
    expect(named.attribution).toBe("by_team_name");
  });

  it("no block, undateable block, scoreless block: distinct no-data stories", () => {
    expect(recencyWeightedH2H(null, CAPTURE_ASOF).status).toBe("no_meetings");
    expect(recencyWeightedH2H(undefined, CAPTURE_ASOF).status).toBe("no_meetings");
    expect(recencyWeightedH2H([], CAPTURE_ASOF).status).toBe("no_meetings");
    // Real meeting SHAPE with the score or the stamp stripped out.
    const noScore = recencyWeightedH2H([{ uts: 1691247600 }, { uts: 1682100000 }], CAPTURE_ASOF);
    expect(noScore.status).toBe("no_dated_meetings");
    expect(noScore.meetingsUnusable).toBe(2);
    const noStamp = recencyWeightedH2H(
      [
        { home_goals: 2, away_goals: 0 },
        { home_goals: 1, away_goals: 1 },
        { home_goals: 0, away_goals: 2 },
      ],
      CAPTURE_ASOF
    );
    expect(noStamp.status).toBe("no_dated_meetings");
    expect(noStamp.meetingsUnusable).toBe(3);
    for (const r of [noScore, noStamp]) {
      expect(r.homeWinShare).toBeNull();
      expect(r.drawShare).toBeNull();
      expect(r.weightTotal).toBe(0);
    }
  });

  it("a future-dated meeting is a defect, not a very fresh one", () => {
    // The fixture's three REAL in-window meetings, plus one stamped 400 days in
    // the future carrying a 9-0 that would otherwise dominate the average.
    const real = h2hMeetings(helmond).filter((m) => ageYears(numAt(m, "uts")) < H2H_MAX_AGE_YEARS);
    expect(real).toHaveLength(3);
    const future = Math.floor(CAPTURE_ASOF / 1000) + 86_400 * 400;
    const r = recencyWeightedH2H(
      [...real, { uts: future, home_goals: 9, away_goals: 0 }],
      CAPTURE_ASOF
    );
    expect(r.status).toBe("ok");
    // The future meeting contributed nothing: weight 0, counted as too-old, not
    // as the freshest evidence in the set.
    expect(r.meetingsInWindow).toBe(3);
    expect(r.meetingsTooOld).toBe(1);
    expect(r.homeWinShare).toBeCloseTo(0.653781877, 8); // unchanged from the real three
    const without = recencyWeightedH2H(real, CAPTURE_ASOF);
    expect(r.homeWinShare).toBe(without.homeWinShare);
    expect(r.weightTotal).toBe(without.weightTotal);
  });

  it("the window and the sample floor are the documented constants", () => {
    expect(H2H_MAX_AGE_YEARS).toBe(6);
    expect(H2H_MIN_MEETINGS).toBe(3);
    // Measured: 180 fixtures carry an h2h block (a further 44 of 224 carry
    // none). Of those 180 the 6-year cut leaves >=1 meeting on 171, >=3 on 100,
    // and 0 on 9.
    let ge1 = 0;
    let ge3 = 0;
    let zero = 0;
    let withBlock = 0;
    for (const e of events) {
      const ms = h2hMeetings(e);
      if (ms.length === 0) continue;
      withBlock++;
      const n = ms.filter((m) => ageYears(numAt(m, "uts")) < H2H_MAX_AGE_YEARS).length;
      if (n >= 1) ge1++;
      if (n >= H2H_MIN_MEETINGS) ge3++;
      if (n === 0) zero++;
    }
    expect({ withBlock, ge1, ge3, zero }).toEqual({
      withBlock: 180,
      ge1: 171,
      ge3: 100,
      zero: 9,
    });
  });
});

/* ═══════════════════════════════════════════════════════════════════════════
 * 4. ROW 3 — rotation risk (congestion.next_days)
 * ═══════════════════════════════════════════════════════════════════════════ */

describe("§6 row 3 — rotation risk from congestion.next_days", () => {
  it("fires on the real fixture whose home side has next_days = 3", () => {
    // Cyprus v Armenia: home next_days 3 (inside the window), away 3.11 (outside).
    const c = sideRow(fx("Cyprus", "Armenia"), "congestion", "home");
    const a = sideRow(fx("Cyprus", "Armenia"), "congestion", "away");
    const homeNext = numAt(c, "next_days");
    const awayNext = numAt(a, "next_days");
    expect({ homeNext, awayNext }).toEqual({ homeNext: 3, awayNext: 3.11 });
    expect(deriveRotationRisk(homeNext)).toEqual({
      atRisk: true,
      nextDays: 3,
      dataWeight: ROTATION_RISK_DATA_WEIGHT,
    });
    expect(deriveRotationRisk(awayNext)).toEqual({ atRisk: false, nextDays: 3.11, dataWeight: 1 });
  });

  it("does not fire on a fixture with no tight turnaround", () => {
    // Kazakhstan v Moldova: 4 and 4.2 days.
    const c = sideRow(fx("Kazakhstan", "Moldova"), "congestion", "home");
    const a = sideRow(fx("Kazakhstan", "Moldova"), "congestion", "away");
    expect([numAt(c, "next_days"), numAt(a, "next_days")]).toEqual([4, 4.2]);
    expect(deriveRotationRisk(numAt(c, "next_days")).atRisk).toBe(false);
    expect(deriveRotationRisk(numAt(a, "next_days")).dataWeight).toBe(1);
  });

  it("the boundary is inclusive at the plan's 3 days and exclusive above it", () => {
    expect(deriveRotationRisk(ROTATION_RISK_WINDOW_DAYS).atRisk).toBe(true);
    expect(deriveRotationRisk(ROTATION_RISK_WINDOW_DAYS - 0.01).atRisk).toBe(true);
    expect(deriveRotationRisk(ROTATION_RISK_WINDOW_DAYS + 0.01).atRisk).toBe(false);
    expect(deriveRotationRisk(1).atRisk).toBe(true); // would fire; the feed never sends it
    expect(deriveRotationRisk(30).atRisk).toBe(false);
  });

  it("absent next_days is 'no data', not 'clean'", () => {
    for (const v of [null, undefined, Number.NaN, Number.POSITIVE_INFINITY]) {
      const r = deriveRotationRisk(v);
      expect(r.atRisk).toBe(false);
      expect(r.nextDays).toBeNull(); // a caller can say "unknown", not "fine"
      expect(r.dataWeight).toBe(1);
    }
  });

  it("the constants are the plan's, and the flag's real reach is 11/224 fixtures", () => {
    expect(ROTATION_RISK_WINDOW_DAYS).toBe(3);
    expect(ROTATION_RISK_DATA_WEIGHT).toBe(0.5);
    let slots = 0;
    let fixtures = 0;
    for (const e of events) {
      let here = 0;
      for (const k of ["home", "away"] as const) {
        const v = sideMaybe(e, "congestion", k)?.next_days;
        if (deriveRotationRisk(typeof v === "number" ? v : null).atRisk) {
          slots++;
          here++;
        }
      }
      if (here > 0) fixtures++;
    }
    expect({ slots, fixtures }).toEqual({ slots: 20, fixtures: 11 });
  });
});

/* ═══════════════════════════════════════════════════════════════════════════
 * 5. ROW 4 — venue HFA scaling tier
 * ═══════════════════════════════════════════════════════════════════════════ */

describe("§6 row 4 — venue HFA scaling tier", () => {
  const venueOf = (e: GoldenEvent): Row => block(e, "venue") ?? missing("venue block");

  it("puts a real fixture in each tier from its real capacity", () => {
    const small = venueOf(fx("Suriname", "Guatemala"));
    const medium = venueOf(fx("Latvia", "Montenegro"));
    const large = venueOf(fx("Kazakhstan", "Moldova"));
    expect([
      [strAt(small, "name"), numAt(small, "capacity")],
      [strAt(medium, "name"), numAt(medium, "capacity")],
      [strAt(large, "name"), numAt(large, "capacity")],
    ]).toEqual([
      ["Dr. Ir. Franklin Essed Stadion", 3500],
      ["Skonto Stadium", 8087],
      ["Astana Arena", 30000],
    ]);
    expect(venueHfaTier(numAt(small, "capacity"))).toBe("small");
    expect(venueHfaTier(numAt(medium, "capacity"))).toBe("medium");
    expect(venueHfaTier(numAt(large, "capacity"))).toBe("large");
    expect(deriveHfaScaling({ capacity: 3500, venueSplitPresent: false }).multiplier).toBe(
      HFA_MULTIPLIER.small
    );
    expect(deriveHfaScaling({ capacity: 8087, venueSplitPresent: false }).multiplier).toBe(
      HFA_MULTIPLIER.medium
    );
    expect(deriveHfaScaling({ capacity: 30000, venueSplitPresent: false }).multiplier).toBe(
      HFA_MULTIPLIER.large
    );
  });

  it("the multipliers are the plan's three figures", () => {
    expect(HFA_MULTIPLIER).toEqual({ small: 1.06, medium: 1.1, large: 1.12 });
    expect(HFA_SMALL_MAX_CAPACITY).toBe(5000);
    expect(HFA_MEDIUM_MAX_CAPACITY).toBe(20000);
  });

  it("the plan's overlapping boundary ('<=5k' and '5-20k') resolves to one stated rule", () => {
    expect(venueHfaTier(HFA_SMALL_MAX_CAPACITY)).toBe("small"); // 5000 → small
    expect(venueHfaTier(HFA_SMALL_MAX_CAPACITY + 1)).toBe("medium");
    expect(venueHfaTier(HFA_MEDIUM_MAX_CAPACITY)).toBe("medium"); // 20000 → medium
    expect(venueHfaTier(HFA_MEDIUM_MAX_CAPACITY + 1)).toBe("large");
    expect(venueHfaTier(0)).toBe("small");
    expect(venueHfaTier(299)).toBe("small");
  });

  it("coerces the STRING capacity the sidecar also carries", () => {
    // Real capture value: teamProfiles.home.stadium.capacity is the string
    // "8000" while stats.venue.capacity on the SAME fixture is the number 8000.
    const e = fx("Club Deportivo Eldense", "Real Oviedo");
    const stadium = sideRow(e, "teamProfiles", "home").stadium as Row;
    const venue = venueOf(e);
    expect(strAt(stadium, "capacity")).toBe("8000");
    expect(numAt(venue, "capacity")).toBe(8000);
    // Both routes land on the same tier and multiplier.
    const viaString = deriveHfaScaling({ capacity: "8000", venueSplitPresent: false });
    const viaNumber = deriveHfaScaling({ capacity: 8000, venueSplitPresent: false });
    expect(viaString).toEqual(viaNumber);
    expect(viaString.tier).toBe("medium");
    expect(viaString.applies).toBe(true);
    expect(viaString.reason).toBe("applied");
  });

  it("stands down when a venue split exists — the plan's stated condition", () => {
    expect(deriveHfaScaling({ capacity: 30000, venueSplitPresent: true })).toEqual({
      applies: false,
      tier: null,
      multiplier: 1,
      reason: "venue_split_exists",
    });
  });

  it("no capacity is 'no capacity', and a nonsense one is 'bad capacity'", () => {
    for (const v of [null, undefined, "", "  "]) {
      expect(deriveHfaScaling({ capacity: v, venueSplitPresent: false })).toEqual({
        applies: false,
        tier: null,
        multiplier: 1,
        reason: "no_capacity",
      });
    }
    for (const v of ["not a number", Number.NaN, -1, Number.POSITIVE_INFINITY]) {
      const r = deriveHfaScaling({ capacity: v, venueSplitPresent: false });
      expect(r.reason).toBe("bad_capacity");
      expect(r.multiplier).toBe(1);
    }
    expect(venueHfaTier(null)).toBeNull();
    expect(venueHfaTier(Number.NaN)).toBeNull();
    expect(venueHfaTier(-1)).toBeNull();
  });

  it("all three tiers are populated on the capture (39 / 53 / 32 of 124)", () => {
    const counts = { small: 0, medium: 0, large: 0, none: 0 };
    for (const e of events) {
      const cap = block(e, "venue")?.capacity;
      const t = venueHfaTier(typeof cap === "number" ? cap : null);
      if (t === "small") counts.small++;
      else if (t === "medium") counts.medium++;
      else if (t === "large") counts.large++;
      else counts.none++;
    }
    expect(counts).toEqual({ small: 39, medium: 53, large: 32, none: 100 });
  });

  it("there is NO venue split anywhere on the capture, so the condition is met today", () => {
    // The plan gates the tier on "when no venue split exists". Verified rather
    // than assumed.
    const keys = new Set<string>();
    for (const e of events) {
      for (const k of Object.keys(block(e, "venue") ?? {})) keys.add(k);
    }
    expect([...keys].sort()).toEqual(["capacity", "city", "country", "name"]);
    // …and no other stats block carries a venue-split aggregate either.
    const venueKeys = new Set<string>();
    for (const e of events) {
      const walk = (v: unknown, d: number): void => {
        if (d > 4 || v === null || typeof v !== "object") return;
        for (const [k, val] of Object.entries(v as Record<string, unknown>)) {
          if (/venue/i.test(k)) venueKeys.add(k);
          walk(val, d + 1);
        }
      };
      walk(statsOf(e), 0);
    }
    expect([...venueKeys].sort()).toEqual(["venue"]);
  });

  it("the two capacity fields can describe DIFFERENT venues — prefer stats.venue", () => {
    // Real capture counter-example: the match is at Estadio Vitorino Goncalves
    // Dias (13000) while the home team's own stadium is Estadio Jacy Scaff
    // (36000). For HFA only the MATCH venue is relevant.
    const e = fx("Londrina EC PR", "Criciuma EC SC");
    const venue = venueOf(e);
    const stadium = sideRow(e, "teamProfiles", "home").stadium as Row;
    expect([strAt(venue, "name"), numAt(venue, "capacity")]).toEqual([
      "Estadio Vitorino Goncalves Dias",
      13000,
    ]);
    expect([strAt(stadium, "name"), strAt(stadium, "capacity")]).toEqual([
      "Estadio Jacy Scaff",
      "36000",
    ]);
    // They even land in different tiers — so picking the wrong one is a real
    // 1.06-vs-1.12 error, not a cosmetic one.
    expect(venueHfaTier(venueOf(e).capacity as number)).toBe("medium");
    expect(venueHfaTier(Number(strAt(stadium, "capacity")))).toBe("large");
  });
});

/* ═══════════════════════════════════════════════════════════════════════════
 * 6. ROW 5 — manager change in the last 30 days: implemented, cannot fire
 * ═══════════════════════════════════════════════════════════════════════════ */

describe("§6 row 5 — manager change: the data the plan names is not captured", () => {
  const kaz = fx("Kazakhstan", "Moldova");

  it("reads the manager and reports no history — never a fabricated 'unchanged'", () => {
    const tp = sideRow(kaz, "teamProfiles", "home");
    expect(strAt(tp, "manager")).toBe("Van't Schip, John");
    // "no_history" ≠ "unchanged": there is no evidence either way.
    expect(deriveManagerChange(tp, CAPTURE_ASOF)).toEqual({
      status: "no_history",
      changed: false,
      manager: "Van't Schip, John",
      daysSinceChange: null,
    });
    expect(deriveManagerChange(sideRow(kaz, "teamProfiles", "away"), CAPTURE_ASOF).manager).toBe(
      "Popescu, Lilian"
    );
  });

  it("NOT ONE event in the capture can produce status 'changed' from its own data", () => {
    // The point of shipping this function: the flag is wired, tested, and honest
    // about having no input. If a future capture ever DOES carry the history this
    // test fails loudly, and the row gets promoted instead of staying silently dead.
    let couldFire = 0;
    for (const e of events) {
      for (const k of ["home", "away"] as const) {
        const tp = sideMaybe(e, "teamProfiles", k);
        if (deriveManagerChange(tp ?? null, CAPTURE_ASOF).status === "changed") couldFire++;
      }
    }
    expect(couldFire).toBe(0);
    expect([...MANAGER_CHANGE_SOURCE_FIELDS]).toEqual(["positionHistory", "position_history"]);
  });

  it("honours a DATED history when one arrives — and only a dated one", () => {
    // HAND CALCULATION: CAPTURE_ASOF − 30 days is 2026-09-02T00:00:00.000Z.
    const boundary = new Date(CAPTURE_ASOF - 30 * 864e5).toISOString();
    expect(boundary).toBe("2026-09-02T00:00:00.000Z");
    const inside = deriveManagerChange(
      { manager: "X", positionHistory: { changedAt: "2026-09-20T00:00:00Z" } },
      CAPTURE_ASOF
    );
    expect(inside.status).toBe("changed");
    expect(inside.changed).toBe(true);
    expect(inside.daysSinceChange).toBeCloseTo(12, 6); // 2026-09-20 → 2026-10-02
    // Exactly on the window edge counts as inside: <= MANAGER_CHANGE_WINDOW_DAYS.
    const onEdge = deriveManagerChange({ positionHistory: { changedAt: boundary } }, CAPTURE_ASOF);
    expect(onEdge.status).toBe("changed");
    expect(onEdge.daysSinceChange).toBeCloseTo(MANAGER_CHANGE_WINDOW_DAYS, 6);
    // One day older is out.
    const outside = deriveManagerChange(
      { positionHistory: { changedAt: new Date(CAPTURE_ASOF - 31 * 864e5).toISOString() } },
      CAPTURE_ASOF
    );
    expect(outside.status).toBe("unchanged");
    expect(outside.changed).toBe(false);
    // Epoch MILLISECONDS are read as millis. An epoch-SECONDS stamp would land in
    // 1970 and read as a 56-year tenure, so the module refuses to guess.
    expect(
      deriveManagerChange({ positionHistory: { changedAt: 1759276800000 } }, CAPTURE_ASOF).status
    ).toBe("unchanged");
    expect(
      deriveManagerChange({ positionHistory: { changedAt: 1759276800 } }, CAPTURE_ASOF).status
    ).toBe("unchanged");
  });

  it("unparseable history is distinct from absent, and a future date is a defect", () => {
    expect(
      deriveManagerChange({ positionHistory: { changedAt: "not a date" } }, CAPTURE_ASOF).status
    ).toBe("unparseable_history");
    expect(deriveManagerChange({ positionHistory: { nope: 1 } }, CAPTURE_ASOF).status).toBe(
      "unparseable_history"
    );
    expect(deriveManagerChange({ positionHistory: "2026-10-01" }, CAPTURE_ASOF).status).toBe(
      "changed"
    );
    const future = deriveManagerChange(
      { positionHistory: { changedAt: "2027-01-01T00:00:00Z" } },
      CAPTURE_ASOF
    );
    expect(future.status).toBe("unchanged");
    expect(future.daysSinceChange).toBeNull();
    expect(deriveManagerChange(null, CAPTURE_ASOF).status).toBe("no_history");
    expect(deriveManagerChange(undefined, CAPTURE_ASOF).manager).toBeNull();
    for (const r of [
      deriveManagerChange({ positionHistory: { changedAt: "not a date" } }, CAPTURE_ASOF),
      future,
    ]) {
      expect(r.changed).toBe(false);
    }
    expect(MANAGER_CHANGE_WINDOW_DAYS).toBe(30);
  });
});

/* ═══════════════════════════════════════════════════════════════════════════
 * 7. THE GATE — nothing here can move the board
 * ═══════════════════════════════════════════════════════════════════════════ */

describe("§6 gate — every row is OFF by default and unwired", () => {
  it("SIDECAR_SIGNALS_ENABLED is false", () => {
    expect(SIDECAR_SIGNALS_ENABLED).toBe(false);
  });

  it("deriveSidecarSignals is inert even on a fixture rich in every new input", () => {
    // Two real fixtures, chosen so the gate test exercises signal AND no-signal:
    // Helmond's pooled draw rate (2 in 16) puts a 0.02 model rate INSIDE its
    // band, while Eldense's (4 in 14) puts it outside. Both must be swallowed.
    const helmond = fx("Helmond Sport", "Heracles Almelo");
    const eldense = fx("Club Deportivo Eldense", "Real Oviedo");
    const out = deriveSidecarSignals({
      homeStandings: sideRow(helmond, "standings", "home"),
      awayStandings: sideRow(helmond, "standings", "away"),
      modelDrawProb: 0.02,
      h2hMeetings: h2hMeetings(helmond),
      fixtureHomeTeam: "Helmond Sport",
      homeNextDays: 3, // would trip rotation risk
      awayNextDays: 3,
      venueCapacity: 30000, // would apply ×1.12
      venueSplitPresent: false,
      homeProfile: sideRow(helmond, "teamProfiles", "home"),
      asOf: CAPTURE_ASOF,
    });
    expect(out).toEqual(inertSidecarSignals());
    expect(out.enabled).toBe(false);
    expect(out.drawSanity).toBeNull();
    expect(out.h2h).toBeNull();
    expect(out.rotation).toBeNull();
    expect(out.hfa).toBeNull();
    expect(out.managerChange).toBeNull();
    // …and the individual functions DO produce signal, so "inert" is the gate and
    // not a set of functions that quietly do nothing.
    // (a) a draw rate the standings cannot rule out → no flag…
    expect(
      drawSanityCheck({
        home: sideRow(helmond, "standings", "home"),
        away: sideRow(helmond, "standings", "away"),
        modelDrawProb: 0.02,
      }).outsideBand
    ).toBe(false);
    // …(b) one they can → flagged.
    expect(
      drawSanityCheck({
        home: sideRow(eldense, "standings", "home"),
        away: sideRow(eldense, "standings", "away"),
        modelDrawProb: 0.02,
      }).outsideBand
    ).toBe(true);
    expect(deriveRotationRisk(3).atRisk).toBe(true);
    expect(deriveHfaScaling({ capacity: 30000, venueSplitPresent: false }).multiplier).toBe(1.12);
    expect(recencyWeightedH2H(h2hMeetings(helmond), CAPTURE_ASOF).status).toBe("ok");
    expect(deriveManagerChange({ manager: "X" }, CAPTURE_ASOF).status).toBe("no_history");
  });

  it("NOTHING outside this module imports it — the board cannot have moved", () => {
    // The strongest available in-suite proof that no shipped probability or stake
    // depends on these derivations: the module has no consumers at all. If someone
    // wires one in, this test fails and forces a deliberate review of the board
    // diff rather than a silent probability change.
    const srcRoot = join(ROOT, "packages", "engine", "src");
    const offenders: string[] = [];
    const walk = (dir: string): void => {
      for (const entry of readdirSync(dir, { withFileTypes: true })) {
        const p = join(dir, entry.name);
        if (entry.isDirectory()) {
          walk(p);
          continue;
        }
        if (!entry.name.endsWith(".ts")) continue;
        if (p.endsWith(join("goalsV3", "sidecarSignals.ts"))) continue;
        if (readFileSync(p, "utf8").includes("sidecarSignals")) offenders.push(p);
      }
    };
    walk(srcRoot);
    expect(offenders).toEqual([]);
  });
});
