/** [W5a — METHOD §10.7 / §13.4(h)] Per-slip booking safety.
 *
 *  What these tests pin:
 *   - every constant comes from contract/method_params.json (not a copy);
 *   - a leg is dropped on a >4% price fall, a sub-1.25 price, a vanished
 *     market, or a kickoff inside 10 minutes — and every drop is logged with
 *     its reason and the stale vs live odds;
 *   - a dropped fixture is blacklisted for THAT slip only and the slip is
 *     refilled from its ranked pool with the per-type cap + limit re-applied;
 *   - a booked leg whose SportyBet market name OR outcome differs from the
 *     intended leg is dropped and the slip re-booked (never re-bound);
 *   - rounds stop at booking.max_rounds and ship no code;
 *   - with no drop the slip is booked once, untouched.
 *  No network: fetchEventData / book are fakes. */
import { cpSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  applyMarketTypeCap,
  type BookAsIntent,
  type BookingSafetyParams,
  benterC,
  bookAsBindMismatch,
  bookSlipWithSafety,
  boundMarketMismatch,
  evGateOf,
  liveFairOf,
  liveValueVerdict,
  loadBookingSafetyParams,
  parseAhOutcome,
  parseEuroHandicapOutcome,
  priceGuardMode,
  priceWindowDrop,
  type SafetyBookOutcome,
  type SafetyBoundLeg,
  type SafetyLeg,
  type SafetyMapping,
  type SlipSafetyDeps,
  shinFair,
} from "../src/reprice.js";
import { ELEVEN_ROOT } from "./fixtures/elevenRoot.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = resolve(HERE, "..", "..", "..");

const NOW = new Date("2026-10-09T12:00:00Z");
const PARAMS: BookingSafetyParams = loadBookingSafetyParams(ELEVEN_ROOT); // frozen pre-2026-10-15 constants

/** Event data the fakes understand: what the live book currently says. */
interface LiveEvent {
  live?: number;
  offered?: boolean;
  suspended?: boolean;
  estimateStartTime?: number;
  /** The live market list (SportyBet shape) the value re-check de-vigs. */
  markets?: unknown[];
}

interface Leg extends SafetyLeg {
  eventId: string;
}

const leg = (id: string, over: Partial<Leg> = {}): Leg => ({
  fixture: `Home ${id} v Away ${id}`,
  eventId: `sr:match:${id}`,
  market: "Over 2.5 Goals",
  marketType: "over25",
  odds: 1.9,
  kickoffUtc: "2026-10-09T18:00:00Z",
  ...over,
});

const OVER: SafetyMapping = { sportyMarket: "Over/Under", sportySelection: "Over 2.5" };

interface Harness {
  deps: SlipSafetyDeps<Leg, string>;
  fetched: string[];
  booked: Leg[][];
  rebuilds: ReadonlySet<string>[];
  logs: string[];
}

/** `pool` is the slip's ranked pool; `initial` is what the slip started with. */
function harness(opts: {
  pool: Leg[];
  live?: Record<string, LiveEvent>;
  fetchFails?: string[];
  mapping?: (market: string) => SafetyMapping | null;
  /** Override what the fake booker reports as bound, per eventId. */
  bound?: (
    leg: Leg,
    round: number
  ) => { sportyMarket?: string; selectionLabel?: string; boundOdds?: number } | null;
  unmatched?: (leg: Leg, round: number) => boolean;
  /** The booker silently leaves this leg out of BOTH lists (finding 9). */
  omit?: (leg: Leg, round: number) => boolean;
  /** Clock override (finding 4: time passes between rounds). */
  now?: () => Date;
  /** Called on every rebuild, before the next round (mutate the live book here). */
  onRebuild?: (round: number) => void;
  limit?: number;
}): Harness {
  const fetched: string[] = [];
  const booked: Leg[][] = [];
  const rebuilds: ReadonlySet<string>[] = [];
  const logs: string[] = [];
  const mapping = opts.mapping ?? (() => OVER);
  const deps: SlipSafetyDeps<Leg, string> = {
    now: opts.now ?? (() => NOW),
    log: (l) => logs.push(l),
    fetchEventData: async (eventId) => {
      fetched.push(eventId);
      if (opts.fetchFails?.includes(eventId)) return { data: null, reason: "http_500" };
      return { data: opts.live?.[eventId] ?? { live: undefined, offered: true }, reason: null };
    },
    resolveLive: (data, target) => {
      const d = data as LiveEvent;
      if (d.suspended) return { matched: false, liveOdds: null, suspended: true };
      if (d.offered === false) return { matched: false, liveOdds: null, suspended: false };
      return { matched: true, liveOdds: d.live ?? target.odds, suspended: false };
    },
    mapMarket: (market) => mapping(market),
    book: async (legs): Promise<SafetyBookOutcome<string>> => {
      booked.push([...legs]);
      const round = booked.length;
      const bookedLegs = [];
      const unmatched = [];
      for (const l of legs) {
        const [home, away] = l.fixture.split(" v ");
        const pick = { home: home ?? "", away: away ?? "", market: l.market, eventId: l.eventId };
        if (opts.omit?.(l, round)) continue;
        if (opts.unmatched?.(l, round)) {
          unmatched.push(pick);
          continue;
        }
        const m = mapping(l.market);
        const override = opts.bound?.(l, round) ?? {};
        bookedLegs.push({
          pick,
          selectionLabel: override.selectionLabel ?? m?.sportySelection ?? "",
          sportyMarket: override.sportyMarket ?? m?.sportyMarket ?? "",
          ...(override.boundOdds !== undefined ? { boundOdds: override.boundOdds } : {}),
        });
      }
      return { code: `CODE${round}`, bookedLegs, unmatched, raw: `raw${round}` };
    },
    rebuild: (blacklist) => {
      rebuilds.push(new Set(blacklist));
      opts.onRebuild?.(rebuilds.length);
      const pool = opts.pool.filter((p) => !blacklist.has(p.eventId) && !blacklist.has(p.fixture));
      return pool.slice(0, opts.limit ?? PARAMS.maxPicks);
    },
  };
  return { deps, fetched, booked, rebuilds, logs };
}

describe("loadBookingSafetyParams — constants come from the contract", () => {
  it("matches the frozen eleven-slip contract (fixtures/eleven_root)", () => {
    const raw = JSON.parse(
      readFileSync(join(ELEVEN_ROOT, "contract", "method_params.json"), "utf8")
    ) as {
      booking: { reprice_min_ratio: number; odds_min: number; max_rounds: number };
      kickoff: { booking_min_minutes: number };
      caps: { max_picks: number; max_same_market_per_slip: number };
      gates: { edge_min: number; ev_min: number; goalrich_low_floor: number };
      devig: { z_tol: number; max_iter: number };
    };
    expect(PARAMS).toEqual({
      repriceMinRatio: raw.booking.reprice_min_ratio,
      oddsMin: raw.booking.odds_min,
      bookingMinMinutes: raw.kickoff.booking_min_minutes,
      maxRounds: raw.booking.max_rounds,
      maxSameMarketPerSlip: raw.caps.max_same_market_per_slip,
      maxPicks: raw.caps.max_picks,
      // [WP1] gates.goalrich_low_floor, read tolerantly (an older contract still loads)
      goalrichLowFloor: raw.gates.goalrich_low_floor,
      // alpha / beta may legitimately come from a learned contract/method_state.json
      liveValue: expect.objectContaining({
        edgeMin: raw.gates.edge_min,
        evMin: raw.gates.ev_min,
        zTol: raw.devig.z_tol,
        maxIter: raw.devig.max_iter,
      }),
      // [§18] eleven-slip floors / gates, loaded from slips.* / dc12.* / gates.*
      slipRules: expect.objectContaining({ lowOddsFloor: 1.01, goalrichOverFloor: 1.1 }),
    });
    expect(PARAMS.liveValue?.edgeMin).toBe(0.03);
    expect(PARAMS.liveValue?.evMin).toBe(0);
    expect(PARAMS.repriceMinRatio).toBe(0.96);
    expect(PARAMS.oddsMin).toBe(1.25);
    expect(PARAMS.bookingMinMinutes).toBe(10);
    expect(PARAMS.maxRounds).toBe(8);
    expect(PARAMS.maxSameMarketPerSlip).toBe(12);
    expect(PARAMS.maxPicks).toBe(39);
    expect(PARAMS.goalrichLowFloor).toBe(1.15);
  });
});

describe("priceWindowDrop — [WP1] BHU floor and low-floor survival", () => {
  it("a BHU leg (no own floor) is held to booking.odds_min 1.25", () => {
    expect(priceWindowDrop({ odds: 1.3 }, 1.24, PARAMS)?.reason).toBe("ODDS_BELOW_MIN");
    expect(priceWindowDrop({ odds: 1.3 }, 1.25, PARAMS)).toBeNull();
  });

  it("a low-floor leg with stale odds in [1.15, 1.25) survives while live >= 1.15", () => {
    const leg = { odds: 1.2, oddsFloor: 1.01 };
    // 1.16 clears the survival floor, the slip floor and the drift rule (0.9667 >= 0.96)
    expect(priceWindowDrop(leg, 1.16, PARAMS)).toBeNull();
    expect(priceWindowDrop(leg, 1.14, PARAMS)?.reason).toBe("ODDS_BELOW_MIN");
    // the goal-rich Over floor behaves the same way
    expect(priceWindowDrop({ odds: 1.2, oddsFloor: 1.1 }, 1.16, PARAMS)).toBeNull();
    expect(priceWindowDrop({ odds: 1.2, oddsFloor: 1.1 }, 1.14, PARAMS)?.reason).toBe(
      "ODDS_BELOW_MIN"
    );
  });

  it("the 1.15 survival floor does not apply at or above the default-floor band", () => {
    // stale 1.30 with a low floor: the slip floor and the drift rule decide
    expect(priceWindowDrop({ odds: 1.3, oddsFloor: 1.01 }, 1.26, PARAMS)).toBeNull();
  });

  it("BHU15_NO takes the generic vote-edge gate until the contract names its own", () => {
    expect(PARAMS.slipRules?.gateByKind).toMatchObject({ BHU15_NO: 0.03 });
  });
});

describe("applyMarketTypeCap", () => {
  it("counts every Asian Handicap rung as ONE type", () => {
    const items = ["ah_home_minus1", "ah_away_plus05", "ah_home_minus025", "over25", "over25"].map(
      (marketType, i) => ({ marketType, i })
    );
    const kept = applyMarketTypeCap(items, (x) => x.marketType, 2);
    expect(kept.map((x) => x.i)).toEqual([0, 1, 3, 4]);
  });

  it("applies the overall limit and keeps order", () => {
    const items = ["a", "b", "c", "d"].map((marketType) => ({ marketType }));
    expect(applyMarketTypeCap(items, (x) => x.marketType, 5, 3).map((x) => x.marketType)).toEqual([
      "a",
      "b",
      "c",
    ]);
  });
});

describe("bookSlipWithSafety — no-drop path", () => {
  it("books the initial legs exactly once, with no refill and no drops", async () => {
    const legs = [leg("1"), leg("2"), leg("3")];
    const h = harness({ pool: legs, live: { "sr:match:1": { live: 1.9 } } });
    const res = await bookSlipWithSafety(legs, h.deps, PARAMS);
    expect(h.booked).toHaveLength(1);
    expect(h.booked[0]).toEqual(legs);
    expect(h.rebuilds).toHaveLength(0);
    expect(res.drops).toEqual([]);
    expect(res.rounds).toBe(1);
    expect(res.exhausted).toBe(false);
    expect(res.outcome?.code).toBe("CODE1");
    expect(res.outcome?.raw).toBe("raw1");
  });

  it("keeps a price that fell by less than 4% (1.83 vs 1.90 = 0.963)", async () => {
    const legs = [leg("1")];
    const h = harness({ pool: legs, live: { "sr:match:1": { live: 1.83 } } });
    const res = await bookSlipWithSafety(legs, h.deps, PARAMS);
    expect(res.drops).toEqual([]);
    expect(h.booked).toHaveLength(1);
  });

  it("keeps a leg whose live fetch failed (a network blip must not delete picks)", async () => {
    const legs = [leg("1"), leg("2")];
    const h = harness({ pool: legs, fetchFails: ["sr:match:1"] });
    const res = await bookSlipWithSafety(legs, h.deps, PARAMS);
    expect(res.drops).toEqual([]);
    expect(h.booked[0]).toEqual(legs);
    // ... but never silently: the unpriced leg is listed (no p / fair to judge it on)
    expect(res.unverified.map((u) => u.eventId)).toEqual(["sr:match:1"]);
    expect(res.unverified[0]?.reason).toBe("http_500");
    expect(h.logs.some((l) => l.includes("LIVE_UNVERIFIED"))).toBe(true);
  });
});

describe("bookSlipWithSafety — LIVE_UNVERIFIED margin policy (live fetch failed after retries)", () => {
  const lv = PARAMS.liveValue as NonNullable<BookingSafetyParams["liveValue"]>;
  const BOOK_AS: BookAsIntent = {
    market_name: "Over/Under",
    specifier: "total=2.5",
    selection_desc: "Over 2.5",
  };
  const dleg = (id: string, p: number, fair: number, odds: number, over: Partial<Leg> = {}): Leg =>
    leg(id, { modelProb: p, marketFair: fair, odds, bookAs: BOOK_AS, ...over });
  /** The fake booker reports the live triple a directive leg bound (as the real one does). */
  const bindsExactly = (h: Harness): Harness => {
    const book0 = h.deps.book;
    h.deps.book = async (legs) => {
      const out = await book0(legs);
      return {
        ...out,
        bookedLegs: out.bookedLegs.map((b) => ({
          ...b,
          boundMarket: BOOK_AS.market_name,
          boundSpecifier: BOOK_AS.specifier,
          boundOutcome: BOOK_AS.selection_desc,
        })),
      };
    };
    return h;
  };

  it("the margin bars are gates.edge_min + 0.02 and gates.ev_min + 0.02", () => {
    expect(lv.edgeMin + 0.02).toBeCloseTo(0.05, 12);
    expect(lv.evMin + 0.02).toBeCloseTo(0.02, 12);
  });

  it("keeps a leg that clears both bars at the stale price - and lists it with its numbers", async () => {
    const legs = [dleg("1", 0.7, 0.5, 1.9)];
    const h = bindsExactly(harness({ pool: legs, fetchFails: ["sr:match:1"] }));
    const res = await bookSlipWithSafety(legs, h.deps, PARAMS);
    expect(res.drops).toEqual([]);
    expect(h.booked).toHaveLength(1);
    expect(res.unverified).toHaveLength(1);
    const u = res.unverified[0];
    expect(u).toMatchObject({ eventId: "sr:match:1", reason: "http_500", staleOdds: 1.9 });
    expect(u?.edgeStale).toBeCloseTo(0.2, 9);
    const c = benterC(0.7, 0.5, lv.alpha, lv.beta) as number;
    expect(u?.evGateStale).toBeCloseTo(evGateOf(c, 0, 1.9), 9);
    expect(h.logs.some((l) => l.includes("LIVE_UNVERIFIED (leg kept, stale price)"))).toBe(true);
  });

  it("drops a leg whose stale EDGE is under edge_min + 0.02, and refills", async () => {
    const thin = dleg("1", 0.54, 0.5, 1.9); // edge 0.04 < 0.05
    const next = dleg("2", 0.7, 0.5, 1.9);
    const h = bindsExactly(harness({ pool: [thin, next], fetchFails: ["sr:match:1"], limit: 1 }));
    const res = await bookSlipWithSafety([thin], h.deps, PARAMS);
    expect(res.drops).toHaveLength(1);
    expect(res.drops[0]).toMatchObject({
      reason: "LIVE_UNVERIFIED_THIN",
      stage: "reprice",
      eventId: "sr:match:1",
      liveOdds: null,
    });
    expect(res.drops[0]?.detail).toContain("http_500");
    expect(h.booked.flat().map((l) => l.eventId)).toEqual(["sr:match:2"]);
    expect(res.unverified).toEqual([]);
  });

  it("drops a leg whose stale EV gate is under ev_min + 0.02 even when the edge is fine", async () => {
    const thinEv = dleg("1", 0.62, 0.56, 1.65); // edge 0.06 >= 0.05, EV_gate ~ -0.026
    const c = benterC(0.62, 0.56, lv.alpha, lv.beta) as number;
    expect(0.62 - 0.56).toBeGreaterThanOrEqual(0.05 - 1e-12);
    expect(evGateOf(c, 0, 1.65)).toBeLessThan(0.02);
    const h = bindsExactly(harness({ pool: [thinEv], fetchFails: ["sr:match:1"] }));
    const res = await bookSlipWithSafety([thinEv], h.deps, PARAMS);
    expect(res.drops[0]?.reason).toBe("LIVE_UNVERIFIED_THIN");
    expect(res.drops[0]?.detail).toContain("EV_gate_stale");
    expect(h.booked).toHaveLength(0);
  });

  it("a push share Q enters the stale EV gate (c*(1-Q)*o + Q - 1)", async () => {
    const withPush = dleg("1", 0.7, 0.5, 1.9, { pushProb: 0.2 });
    const h = bindsExactly(harness({ pool: [withPush], fetchFails: ["sr:match:1"] }));
    const res = await bookSlipWithSafety([withPush], h.deps, PARAMS);
    const c = benterC(0.7, 0.5, lv.alpha, lv.beta) as number;
    expect(res.unverified[0]?.evGateStale).toBeCloseTo(evGateOf(c, 0.2, 1.9), 9);
  });

  it("a directive leg with no p / fair is dropped (not booked blind); a legacy one is kept and listed", async () => {
    const noEvidence = dleg("1", 0.7, 0.5, 1.9, { modelProb: null, marketFair: null });
    const legacy = leg("2");
    const h = bindsExactly(
      harness({ pool: [noEvidence, legacy], fetchFails: ["sr:match:1", "sr:match:2"] })
    );
    const res = await bookSlipWithSafety([noEvidence, legacy], h.deps, PARAMS);
    expect(res.drops.map((d) => [d.eventId, d.reason])).toEqual([
      ["sr:match:1", "LIVE_UNVERIFIED_THIN"],
    ]);
    expect(res.unverified.map((u) => u.eventId)).toEqual(["sr:match:2"]);
  });

  it("without contract thresholds the leg is kept but still listed", async () => {
    const legs = [dleg("1", 0.54, 0.5, 1.9)];
    const h = bindsExactly(harness({ pool: legs, fetchFails: ["sr:match:1"] }));
    const { liveValue: _omit, ...noLv } = PARAMS;
    const res = await bookSlipWithSafety(legs, h.deps, noLv);
    expect(res.drops).toEqual([]);
    expect(res.unverified).toHaveLength(1);
  });

  it("a persistent fetch failure is not re-fetched (and not re-backed-off) in later rounds", async () => {
    const a = dleg("1", 0.7, 0.5, 1.9);
    const b = leg("2");
    const h = bindsExactly(
      harness({
        pool: [a, b, leg("3")],
        fetchFails: ["sr:match:1"],
        unmatched: (l, round) => l.eventId === "sr:match:2" && round === 1,
      })
    );
    const res = await bookSlipWithSafety([a, b], h.deps, PARAMS);
    expect(res.rounds).toBeGreaterThan(1);
    expect(h.fetched.filter((id) => id === "sr:match:1")).toHaveLength(1);
    // the final round's unverified list still names the kept leg
    expect(res.unverified.map((u) => u.eventId)).toContain("sr:match:1");
  });

  it("a leg whose fetch succeeds is never listed", async () => {
    const legs = [dleg("1", 0.54, 0.5, 1.9)];
    const h = bindsExactly(harness({ pool: legs, live: { "sr:match:1": { live: 1.9 } } }));
    const res = await bookSlipWithSafety(legs, h.deps, PARAMS);
    expect(res.unverified).toEqual([]);
  });
});

describe("bookSlipWithSafety — live re-price drops", () => {
  it("drops a leg whose live price fell > 4% (1.80 vs 1.90 = 0.947), logs it, refills", async () => {
    const pool = [leg("1"), leg("2"), leg("3")];
    const h = harness({ pool, live: { "sr:match:1": { live: 1.8 } } });
    const res = await bookSlipWithSafety([pool[0], pool[1]] as Leg[], h.deps, PARAMS);
    expect(res.drops).toHaveLength(1);
    const d = res.drops[0];
    expect(d).toMatchObject({
      reason: "ODDS_DRIFT",
      stage: "reprice",
      round: 1,
      fixture: "Home 1 v Away 1",
      eventId: "sr:match:1",
      staleOdds: 1.9,
      liveOdds: 1.8,
    });
    expect(d?.detail).toContain("0.947");
    // fixture 1 never reaches the book; the next-ranked leg (3) fills in
    expect(h.booked).toHaveLength(1);
    expect(h.booked[0]?.map((l) => l.eventId)).toEqual(["sr:match:2", "sr:match:3"]);
    expect(h.rebuilds[0]?.has("sr:match:1")).toBe(true);
    expect(h.logs.some((l) => l.includes("ODDS_DRIFT") && l.includes("stale 1.9 live 1.8"))).toBe(
      true
    );
    // round 1 drops + refills; round 2 re-prices the refilled leg and books
    expect(res.rounds).toBe(2);
    expect(res.outcome?.code).toBe("CODE1");
  });

  it("drops a leg whose live price is under odds_min even when the ratio is fine", async () => {
    const pool = [leg("1", { odds: 1.27 }), leg("2")];
    const h = harness({ pool, live: { "sr:match:1": { live: 1.2 } } });
    const res = await bookSlipWithSafety([pool[0]] as Leg[], h.deps, PARAMS);
    expect(res.drops[0]).toMatchObject({
      reason: "ODDS_BELOW_MIN",
      staleOdds: 1.27,
      liveOdds: 1.2,
    });
    expect(h.booked[0]?.map((l) => l.eventId)).toEqual(["sr:match:2"]);
  });

  it("drops a leg kicking off in < 10 minutes without fetching it; keeps one at 11", async () => {
    const soon = leg("1", { kickoffUtc: "2026-10-09T12:09:00Z" });
    const ok = leg("2", { kickoffUtc: "2026-10-09T12:11:00Z" });
    const next = leg("3");
    const h = harness({ pool: [soon, ok, next] });
    const res = await bookSlipWithSafety([soon, ok], h.deps, PARAMS);
    expect(res.drops).toHaveLength(1);
    expect(res.drops[0]).toMatchObject({ reason: "KICKOFF_TOO_CLOSE", fixture: soon.fixture });
    expect(h.fetched).not.toContain("sr:match:1");
    expect(h.booked[0]?.map((l) => l.eventId)).toEqual(["sr:match:2", "sr:match:3"]);
  });

  it("uses the LIVE kickoff (estimateStartTime) when the book moved it forward", async () => {
    const a = leg("1", { kickoffUtc: "2026-10-09T18:00:00Z" });
    const b = leg("2");
    const h: Harness = harness({
      pool: [a, b],
      live: { "sr:match:1": { live: 1.9, estimateStartTime: NOW.getTime() + 5 * 60_000 } },
    });
    const res = await bookSlipWithSafety([a], h.deps, PARAMS);
    expect(res.drops[0]?.reason).toBe("KICKOFF_TOO_CLOSE");
  });

  it("drops a market that is no longer offered and a suspended one", async () => {
    const pool = [leg("1"), leg("2"), leg("3")];
    const h: Harness = harness({
      pool,
      live: { "sr:match:1": { offered: false }, "sr:match:2": { suspended: true } },
    });
    const res = await bookSlipWithSafety([pool[0], pool[1]] as Leg[], h.deps, PARAMS);
    expect(res.drops.map((d) => d.reason)).toEqual(["NOT_OFFERED", "NOT_OFFERED"]);
    expect(res.drops[1]?.detail).toContain("suspended");
    expect(h.booked[0]?.map((l) => l.eventId)).toEqual(["sr:match:3"]);
  });

  it("blacklists per slip: a second slip with the same pool is unaffected", async () => {
    const pool = [leg("1"), leg("2")];
    const a = harness({ pool, live: { "sr:match:1": { live: 1.0 } } });
    await bookSlipWithSafety([pool[0]] as Leg[], a.deps, PARAMS);
    const b = harness({ pool });
    const resB = await bookSlipWithSafety([pool[0]] as Leg[], b.deps, PARAMS);
    expect(resB.drops).toEqual([]);
    expect(b.booked[0]?.map((l) => l.eventId)).toEqual(["sr:match:1"]);
  });
});

describe("bookSlipWithSafety — refill", () => {
  it("pulls the next-ranked legs in rank order, one per dropped leg", async () => {
    const pool = ["1", "2", "3", "4", "5"].map((i) => leg(i));
    const live = { "sr:match:1": { live: 1.0 }, "sr:match:3": { live: 1.0 } };
    const h = harness({ pool, live, limit: 3 });
    const res = await bookSlipWithSafety(pool.slice(0, 3), h.deps, PARAMS);
    // 1 and 3 dropped; pool minus {1,3}, limit 3 => 2,4,5
    expect(h.booked[0]?.map((l) => l.eventId)).toEqual(["sr:match:2", "sr:match:4", "sr:match:5"]);
    expect(res.drops.map((d) => d.eventId)).toEqual(["sr:match:1", "sr:match:3"]);
  });

  it("re-applies the per-type cap to the refilled slip", async () => {
    const params = { ...PARAMS, maxSameMarketPerSlip: 2 };
    const over = (i: string) => leg(i, { marketType: "over25" });
    const btts = leg("9", { marketType: "btts_yes", market: "BTTS Yes" });
    const pool = [over("1"), over("2"), over("3"), over("4"), btts];
    // initial: 1,2 (cap 2 over25) + btts; 1 drifts
    const h = harness({ pool, live: { "sr:match:1": { live: 1.0 } } });
    const res = await bookSlipWithSafety([pool[0], pool[1], btts] as Leg[], h.deps, params);
    // rebuild returns 2,3,4,btts => cap keeps 2 over25 (2,3) + btts; never 3 of one type
    const ids = h.booked[0]?.map((l) => l.eventId);
    expect(ids).toEqual(["sr:match:2", "sr:match:3", "sr:match:9"]);
    expect(h.booked[0]?.filter((l) => l.marketType === "over25")).toHaveLength(2);
    // [review F8] the trimmed leg 4 is recorded (SLIP_CAP, stage "cap"), never silent
    expect(res.drops.map((d) => [d.eventId, d.reason, d.stage])).toEqual([
      ["sr:match:1", "ODDS_BELOW_MIN", "reprice"],
      ["sr:match:4", "SLIP_CAP", "cap"],
    ]);
  });

  it("re-applies the slip limit (caps.max_picks) to the refilled slip", async () => {
    const params = { ...PARAMS, maxPicks: 2 };
    const pool = ["1", "2", "3", "4"].map((i) => leg(i, { marketType: `t${i}` }));
    const h = harness({ pool, live: { "sr:match:1": { live: 1.0 } } });
    await bookSlipWithSafety([pool[0], pool[1]] as Leg[], h.deps, params);
    expect(h.booked[0]).toHaveLength(2);
    expect(h.booked[0]?.map((l) => l.eventId)).toEqual(["sr:match:2", "sr:match:3"]);
  });

  it("returns exhausted:false and no outcome when every leg is dropped and the pool is empty", async () => {
    const pool = [leg("1")];
    const h = harness({ pool, live: { "sr:match:1": { live: 1.0 } } });
    const res = await bookSlipWithSafety(pool, h.deps, PARAMS);
    expect(res.legs).toEqual([]);
    expect(res.outcome).toBeNull();
    expect(res.exhausted).toBe(false);
    expect(h.booked).toHaveLength(0);
  });
});

describe("bookSlipWithSafety — bound-market verification", () => {
  const DNB2: SafetyMapping = {
    sportyMarket: "2nd Half - Draw No Bet",
    sportySelection: "Home",
  };
  const dnbLeg = (i: string) =>
    leg(i, { market: "2H DNB Home", marketType: "sh_dnb_home", odds: 1.6 });

  it('drops a leg bound as "Draw No Bet" when "2nd Half - Draw No Bet" was intended, then re-books', async () => {
    const bad = dnbLeg("1");
    const fill = leg("2");
    const h: Harness = harness({
      pool: [bad, fill],
      mapping: (m) => (m === "2H DNB Home" ? DNB2 : OVER),
      bound: (l) => (l.eventId === "sr:match:1" ? { sportyMarket: "Draw No Bet" } : null),
    });
    const res = await bookSlipWithSafety([bad], h.deps, PARAMS);
    expect(h.booked).toHaveLength(2);
    expect(h.booked[0]?.map((l) => l.eventId)).toEqual(["sr:match:1"]);
    expect(h.booked[1]?.map((l) => l.eventId)).toEqual(["sr:match:2"]);
    expect(res.drops).toHaveLength(1);
    expect(res.drops[0]).toMatchObject({
      reason: "WRONG MARKET BOUND",
      stage: "booked",
      round: 1,
      fixture: bad.fixture,
    });
    expect(res.drops[0]?.detail).toContain(
      '"Draw No Bet" bound, "2nd Half - Draw No Bet" intended'
    );
    expect(res.outcome?.code).toBe("CODE2");
    expect(res.rounds).toBe(2);
    expect(h.logs.some((l) => l.includes("WRONG MARKET BOUND"))).toBe(true);
  });

  it("does not accept a prefix: 'Draw No Bet' is not '2nd Half - Draw No Bet'", () => {
    expect(
      boundMarketMismatch(
        {
          pick: { home: "a", away: "b", market: "x" },
          selectionLabel: "Home",
          sportyMarket: "Draw No Bet",
        },
        DNB2
      )
    ).toMatch(/intended/);
    expect(
      boundMarketMismatch(
        {
          pick: { home: "a", away: "b", market: "x" },
          selectionLabel: "Home",
          sportyMarket: "2nd Half - Draw No Bet",
        },
        DNB2
      )
    ).toBeNull();
  });

  it("compares the bound OUTCOME too (Win Either Half: side-blind market name)", () => {
    const wehHome: SafetyMapping = {
      sportyMarket: "Win Either Half",
      sportySelection: "Home",
      exact: { market: "Home Team to Win Either Half", outcome: "Yes" },
    };
    const mk = (over: Record<string, unknown>) => ({
      pick: { home: "a", away: "b", market: "x" },
      selectionLabel: "Yes",
      sportyMarket: "Win Either Half",
      ...over,
    });
    expect(boundMarketMismatch(mk({}), wehHome)).toBeNull();
    expect(boundMarketMismatch(mk({ selectionLabel: "No" }), wehHome)).toMatch(/outcome/);
    // when the booker supplies the live bound header, a wrong side is caught
    expect(
      boundMarketMismatch(mk({ boundMarket: "Away Team to Win Either Half" }), wehHome)
    ).toMatch(/bound header/);
    expect(
      boundMarketMismatch(mk({ boundMarket: "Home Team to Win Either Half" }), wehHome)
    ).toBeNull();
  });

  it("tolerates the real-label spellings the resolver binds (DC aliases, +1.0 vs +1, brackets)", () => {
    const base = { pick: { home: "a", away: "b", market: "x" } };
    expect(
      boundMarketMismatch(
        { ...base, selectionLabel: "Home or Draw", sportyMarket: "Double Chance" },
        { sportyMarket: "Double Chance", sportySelection: "1X" }
      )
    ).toBeNull();
    expect(
      boundMarketMismatch(
        { ...base, selectionLabel: "Away (+1.0)", sportyMarket: "Asian Handicap" },
        { sportyMarket: "Asian Handicap", sportySelection: "Away +1" }
      )
    ).toBeNull();
    expect(
      boundMarketMismatch(
        { ...base, selectionLabel: "Over 2.5", sportyMarket: "Over/Under" },
        { sportyMarket: "Over/Under", sportySelection: "Under 2.5" }
      )
    ).toMatch(/outcome/);
    // band legs carry identity in the header, so only the market name is checked
    expect(
      boundMarketMismatch(
        { ...base, selectionLabel: "1-3+", sportyMarket: "Goal Bounds" },
        {
          sportyMarket: "Goal Bounds",
          sportySelection: "Away 1-3+",
          exact: { market: "Goal Bounds - Away", band: { lo: 1, hi: 3 } },
        }
      )
    ).toBeNull();
  });

  it("drops a leg whose bound OUTCOME is wrong and re-books without it", async () => {
    const pool = [leg("1"), leg("2")];
    const h: Harness = harness({
      pool,
      bound: (l) => (l.eventId === "sr:match:1" ? { selectionLabel: "Under 2.5" } : null),
    });
    const res = await bookSlipWithSafety([pool[0]] as Leg[], h.deps, PARAMS);
    expect(res.drops[0]?.reason).toBe("WRONG MARKET BOUND");
    expect(res.drops[0]?.detail).toContain("outcome");
    expect(h.booked[1]?.map((l) => l.eventId)).toEqual(["sr:match:2"]);
  });

  it("refills for a leg the booker could not bind; in an outage records every leg but does not refill", async () => {
    const pool = [leg("1"), leg("2"), leg("3")];
    const partial = harness({
      pool,
      unmatched: (l, round) => round === 1 && l.eventId === "sr:match:1",
    });
    const res = await bookSlipWithSafety([pool[0], pool[1]] as Leg[], partial.deps, PARAMS);
    expect(res.drops[0]?.reason).toBe("UNBOOKABLE");
    expect(partial.booked[1]?.map((l) => l.eventId)).toEqual(["sr:match:2", "sr:match:3"]);

    // [finding 9] 0 legs bound: no round is burnt refilling, but every
    // unmatched leg is still RECORDED with its reason (never silently lost).
    const outage = harness({ pool, unmatched: () => true });
    const res2 = await bookSlipWithSafety([pool[0], pool[1]] as Leg[], outage.deps, PARAMS);
    expect(outage.booked).toHaveLength(1);
    expect(outage.rebuilds).toHaveLength(0);
    expect(res2.rounds).toBe(1);
    expect(res2.drops.map((d) => [d.eventId, d.reason, d.stage])).toEqual([
      ["sr:match:1", "UNBOOKABLE", "booked"],
      ["sr:match:2", "UNBOOKABLE", "booked"],
    ]);
    expect(outage.logs.filter((l) => l.includes("UNBOOKABLE"))).toHaveLength(2);
  });
});

describe("bookSlipWithSafety — max_rounds", () => {
  it("stops at booking.max_rounds and ships no code when drops never stop", async () => {
    const params = { ...PARAMS, maxRounds: 3 };
    const pool = ["1", "2", "3", "4", "5", "6"].map((i) => leg(i));
    // whichever leg is first in the book always binds the wrong market
    const h: Harness = harness({
      pool,
      bound: (l, round) => {
        const first = h.booked[round - 1]?.[0];
        return first && first.eventId === l.eventId ? { sportyMarket: "Home/Away" } : null;
      },
    });
    const res = await bookSlipWithSafety([pool[0]] as Leg[], h.deps, params);
    expect(h.booked).toHaveLength(3);
    expect(res.rounds).toBe(3);
    expect(res.exhausted).toBe(true);
    expect(res.outcome).toBeNull();
    expect(res.drops).toHaveLength(3);
    expect(res.drops.map((d) => d.round)).toEqual([1, 2, 3]);
  });

  it("uses the contract max_rounds (8) by default", async () => {
    const pool = Array.from({ length: 20 }, (_, i) => leg(String(i + 1)));
    const h: Harness = harness({
      pool,
      bound: (l, round) => {
        const first = h.booked[round - 1]?.[0];
        return first && first.eventId === l.eventId ? { sportyMarket: "Home/Away" } : null;
      },
    });
    const res = await bookSlipWithSafety([pool[0]] as Leg[], h.deps, PARAMS);
    expect(h.booked).toHaveLength(PARAMS.maxRounds);
    expect(res.exhausted).toBe(true);
  });

  it("a round of price drops that exhausts the rounds also ships no code", async () => {
    const params = { ...PARAMS, maxRounds: 2 };
    const pool = ["1", "2", "3"].map((i) => leg(i));
    const live = Object.fromEntries(pool.map((l) => [l.eventId, { live: 1.0 }]));
    const h = harness({ pool, live, limit: 1 });
    const res = await bookSlipWithSafety([pool[0]] as Leg[], h.deps, params);
    expect(res.exhausted).toBe(true);
    expect(res.outcome).toBeNull();
    expect(h.booked).toHaveLength(0);
  });
});

describe("[finding 4] every round re-checks kickoff and re-prices EVERY leg", () => {
  it("drops a leg that crossed the 10-min buffer by round 2 — without re-fetching it", async () => {
    // A kicks off at 12:15. Round 1 (12:00) passes it; B drifts so a refill
    // round runs, and by round 2 the clock reads 12:06 => A is 9 min out.
    let clock = NOW;
    const a = leg("1", { kickoffUtc: "2026-10-09T12:15:00Z" });
    const b = leg("2");
    const c = leg("3");
    const h = harness({
      pool: [a, b, c],
      live: { "sr:match:2": { live: 1.0 } },
      now: () => clock,
      onRebuild: () => {
        clock = new Date(NOW.getTime() + 6 * 60_000);
      },
    });
    const res = await bookSlipWithSafety([a, b], h.deps, PARAMS);
    expect(res.drops.map((d) => [d.eventId, d.reason, d.round])).toEqual([
      ["sr:match:2", "ODDS_BELOW_MIN", 1],
      ["sr:match:1", "KICKOFF_TOO_CLOSE", 2],
    ]);
    expect(h.fetched.filter((id) => id === "sr:match:1")).toHaveLength(1);
    expect(h.booked.flat().map((l) => l.eventId)).not.toContain("sr:match:1");
    expect(h.booked.at(-1)?.map((l) => l.eventId)).toEqual(["sr:match:3"]);
  });

  it("uses the last LIVE kickoff seen when a later round's fetch fails", async () => {
    let clock = NOW;
    let failA = false;
    const a = leg("1"); // scrape says 18:00, the live book says 12:15
    const b = leg("2");
    const h = harness({
      pool: [a, b, leg("3")],
      live: {
        "sr:match:1": { live: 1.9, estimateStartTime: NOW.getTime() + 15 * 60_000 },
        "sr:match:2": { live: 1.0 },
      },
      now: () => clock,
      onRebuild: () => {
        clock = new Date(NOW.getTime() + 6 * 60_000);
        failA = true;
      },
    });
    const fetch0 = h.deps.fetchEventData;
    h.deps.fetchEventData = async (id) =>
      failA && id === "sr:match:1" ? { data: null, reason: "http_500" } : fetch0(id);
    const res = await bookSlipWithSafety([a, b], h.deps, PARAMS);
    expect(res.drops.find((d) => d.eventId === "sr:match:1")?.reason).toBe("KICKOFF_TOO_CLOSE");
  });

  it("the round that books re-prices the legs that passed an earlier round", async () => {
    // A passes round 1 at 1.90, then falls to 1.50 while B's refill round runs.
    const live: Record<string, LiveEvent> = {
      "sr:match:1": { live: 1.9 },
      "sr:match:2": { live: 1.0 },
    };
    const pool = [leg("1"), leg("2"), leg("3"), leg("4")];
    const h = harness({
      pool,
      live,
      limit: 2,
      onRebuild: () => {
        live["sr:match:1"] = { live: 1.5 };
      },
    });
    const res = await bookSlipWithSafety([pool[0], pool[1]] as Leg[], h.deps, PARAMS);
    expect(res.drops.map((d) => [d.eventId, d.reason, d.round])).toEqual([
      ["sr:match:2", "ODDS_BELOW_MIN", 1],
      ["sr:match:1", "ODDS_DRIFT", 2],
    ]);
    expect(h.booked).toHaveLength(1);
    expect(h.booked[0]?.map((l) => l.eventId)).toEqual(["sr:match:3", "sr:match:4"]);
  });
});

describe("[finding 9] no leg is lost silently", () => {
  it("a leg absent from both booked and unmatched is a NOT_SUBMITTED drop, then refilled", async () => {
    const pool = [leg("1"), leg("2"), leg("3")];
    const h = harness({ pool, omit: (l, round) => round === 1 && l.eventId === "sr:match:2" });
    const res = await bookSlipWithSafety([pool[0], pool[1]] as Leg[], h.deps, PARAMS);
    expect(res.drops).toHaveLength(1);
    expect(res.drops[0]).toMatchObject({
      eventId: "sr:match:2",
      reason: "NOT_SUBMITTED",
      stage: "booked",
    });
    expect(h.booked[1]?.map((l) => l.eventId)).toEqual(["sr:match:1", "sr:match:3"]);
    expect(res.outcome?.code).toBe("CODE2");
  });

  it("when the booker drops EVERY leg before booking, each is still recorded", async () => {
    const pool = [leg("1"), leg("2")];
    const h = harness({ pool, omit: () => true });
    const res = await bookSlipWithSafety(pool, h.deps, PARAMS);
    expect(res.drops.map((d) => d.reason)).toEqual(["NOT_SUBMITTED", "NOT_SUBMITTED"]);
    expect(h.booked).toHaveLength(1);
    expect(h.rebuilds).toHaveLength(0);
  });

  it("carries the booker's unmatched reason; BOOK_AS_NOT_OFFERED keeps its own code", async () => {
    const pool = [leg("1"), leg("2"), leg("3")];
    const h = harness({
      pool,
      unmatched: (l, round) => round === 1 && l.eventId === "sr:match:1",
    });
    const book0 = h.deps.book;
    h.deps.book = async (legs) => {
      const out = await book0(legs);
      return {
        ...out,
        unmatched: out.unmatched.map((u) => ({ ...u, unmatchedReason: "BOOK_AS_NOT_OFFERED" })),
      };
    };
    const res = await bookSlipWithSafety([pool[0], pool[1]] as Leg[], h.deps, PARAMS);
    expect(res.drops[0]).toMatchObject({ reason: "BOOK_AS_NOT_OFFERED", eventId: "sr:match:1" });
    expect(res.drops[0]?.detail).toContain("BOOK_AS_NOT_OFFERED");
  });
});

describe("[findings 1+3] bound-market verification compares intent with the LIVE bind", () => {
  const AH: BookAsIntent = {
    market_name: "Handicap",
    specifier: "hcp=-0.5",
    selection_desc: "Away (+0.5)",
  };
  const bound = (over: Partial<SafetyBoundLeg> = {}): SafetyBoundLeg => ({
    pick: { home: "a", away: "b", market: "x" },
    selectionLabel: "Away (+0.5)",
    sportyMarket: "Handicap",
    boundMarket: "Handicap",
    boundMarketDesc: null,
    boundSpecifier: "hcp=-0.5",
    boundOutcome: "Away (+0.5)",
    boundOutcomeId: "1715",
    ...over,
  });

  it("AH: compares side + SIGNED line, specifier and market", () => {
    expect(bookAsBindMismatch(bound(), AH)).toBeNull();
    expect(bookAsBindMismatch(bound({ boundOutcome: "Away (-0.5)" }), AH)).toMatch(/outcome/);
    expect(bookAsBindMismatch(bound({ boundOutcome: "Home (+0.5)" }), AH)).toMatch(/outcome/);
    expect(bookAsBindMismatch(bound({ boundSpecifier: "hcp=0.5" }), AH)).toMatch(/specifier/);
    expect(bookAsBindMismatch(bound({ boundMarket: "Asian Handicap" }), AH)).toMatch(/market/);
    // number spelling / unicode minus are not identity differences
    expect(
      bookAsBindMismatch(bound({ boundSpecifier: "hcp=−0.50", boundOutcome: "away (+0.50)" }), AH)
    ).toBeNull();
    // zero and whole lines
    const z: BookAsIntent = {
      market_name: "Handicap",
      specifier: "hcp=0",
      selection_desc: "Home (0)",
    };
    expect(
      bookAsBindMismatch(bound({ boundSpecifier: "hcp=0", boundOutcome: "Home (0)" }), z)
    ).toBeNull();
    const w: BookAsIntent = {
      market_name: "Handicap",
      specifier: "hcp=-1",
      selection_desc: "Home (-1.0)",
    };
    expect(
      bookAsBindMismatch(bound({ boundSpecifier: "hcp=-1", boundOutcome: "Home (-1)" }), w)
    ).toBeNull();
    expect(
      bookAsBindMismatch(bound({ boundSpecifier: "hcp=-1", boundOutcome: "Home (+1.0)" }), w)
    ).toMatch(/outcome/);
  });

  it("[2026-11-23 issue 3] 3-way handicap hcp=1:0: exact side + exact (h:a)", () => {
    const eu: BookAsIntent = {
      market_name: "Handicap",
      specifier: "hcp=1:0",
      selection_desc: "Home (1:0)",
    };
    const b = (over: Partial<SafetyBoundLeg> = {}) =>
      bound({ boundSpecifier: "hcp=1:0", boundOutcome: "Home (1:0)", ...over });
    expect(bookAsBindMismatch(b(), eu)).toBeNull();
    expect(bookAsBindMismatch(b({ boundOutcome: "home (1:0)" }), eu)).toBeNull();
    expect(bookAsBindMismatch(b({ boundOutcome: "Away (1:0)" }), eu)).toMatch(/outcome/);
    expect(bookAsBindMismatch(b({ boundOutcome: "Draw (1:0)" }), eu)).toMatch(/outcome/);
    expect(bookAsBindMismatch(b({ boundOutcome: "Home (0:1)" }), eu)).toMatch(/outcome/);
    expect(bookAsBindMismatch(b({ boundSpecifier: "hcp=0:1" }), eu)).toMatch(/specifier/);
    // Draw is a real outcome of the 3-way market
    const draw = { ...eu, selection_desc: "Draw (1:0)" };
    expect(bookAsBindMismatch(b({ boundOutcome: "Draw (1:0)" }), draw)).toBeNull();
    // intent whose (h:a) disagrees with its own specifier is rejected
    expect(bookAsBindMismatch(b(), { ...eu, selection_desc: "Home (2:0)" })).toMatch(
      /3-way handicap/
    );
    expect(parseEuroHandicapOutcome("Home (1:0)")).toEqual({ side: "home", h: 1, a: 0 });
    expect(parseEuroHandicapOutcome("Away (+0.5)")).toBeNull();
    // Asian lines are untouched
    expect(bookAsBindMismatch(bound(), AH)).toBeNull();
  });

  it('"Away 0.5" (a label with its sign lost) is not a valid AH intent', () => {
    expect(bookAsBindMismatch(bound(), { ...AH, selection_desc: "Away 0.5" })).toMatch(
      /not a signed AH/
    );
    expect(parseAhOutcome("Away 0.5")).toBeNull();
    expect(parseAhOutcome("Away (0.5)")).toBeNull();
    expect(parseAhOutcome("Away (+0.5)")).toEqual({ side: "away", line: 0.5 });
    expect(parseAhOutcome("Home (−1.0)")).toEqual({ side: "home", line: -1 });
  });

  it("an unverifiable bind (booker did not report the live triple) is a mismatch", () => {
    const bare: SafetyBoundLeg = {
      pick: { home: "a", away: "b", market: "x" },
      selectionLabel: "Away (+0.5)",
      sportyMarket: "Handicap",
    };
    expect(bookAsBindMismatch(bare, AH)).toMatch(/did not report/);
  });

  it("non-AH: exact outcome; market may match on the live name OR desc", () => {
    const orOver: BookAsIntent = {
      market_name: "Away or Over 2.5",
      specifier: "total=2.5",
      selection_desc: "Yes",
    };
    const b = bound({
      boundMarket: "Away Team Or Over X.5",
      boundMarketDesc: "Away or Over 2.5",
      boundSpecifier: "total=2.5",
      boundOutcome: "Yes",
    });
    expect(bookAsBindMismatch(b, orOver)).toBeNull();
    expect(bookAsBindMismatch({ ...b, boundOutcome: "No" }, orOver)).toMatch(/outcome/);
    const gb: BookAsIntent = { market_name: "Goal Bounds", specifier: "", selection_desc: "3-5+" };
    const ouBind = bound({
      boundMarket: "Over/Under",
      boundSpecifier: "total=2.5",
      boundOutcome: "Over 2.5",
    });
    expect(bookAsBindMismatch(ouBind, gb)).toMatch(/market/);
  });

  it("legacy label path: 1X2 code aliases, live header aliases, AH by signed line", () => {
    const base = { pick: { home: "a", away: "b", market: "x" } };
    // first-half draw maps to "X"; the live outcome is "Draw"
    const fhDraw: SafetyBoundLeg = {
      ...base,
      selectionLabel: "Draw",
      sportyMarket: "1st Half - 1X2",
      boundMarket: "1st Half - 1X2",
    };
    expect(
      boundMarketMismatch(fhDraw, { sportyMarket: "1st Half - 1X2", sportySelection: "X" })
    ).toBeNull();
    expect(
      boundMarketMismatch(
        { ...base, selectionLabel: "Home", sportyMarket: "1X2" },
        { sportyMarket: "1X2", sportySelection: "1" }
      )
    ).toBeNull();
    // BTTS is served as GG/NG: an alias, not a wrong market
    const btts: SafetyBoundLeg = {
      ...base,
      selectionLabel: "Yes",
      sportyMarket: "Both Teams to Score",
      boundMarket: "GG/NG",
    };
    expect(
      boundMarketMismatch(btts, { sportyMarket: "Both Teams to Score", sportySelection: "Yes" })
    ).toBeNull();
    // a prefix variant is a different bet
    const early: SafetyBoundLeg = {
      ...base,
      selectionLabel: "Over 2.5",
      sportyMarket: "Over/Under",
      boundMarket: "Over/Under - Early Goals",
    };
    expect(
      boundMarketMismatch(early, { sportyMarket: "Over/Under", sportySelection: "Over 2.5" })
    ).toMatch(/bound header/);
    const ahMap: SafetyMapping = {
      sportyMarket: "Asian Handicap",
      sportySelection: "Away 0.5",
      line: 0.5,
      family: "asian_handicap",
    };
    const ahBound = (outcome: string): SafetyBoundLeg => ({
      ...base,
      selectionLabel: outcome,
      sportyMarket: "Asian Handicap",
      boundMarket: "Handicap",
      boundOutcome: outcome,
    });
    expect(boundMarketMismatch(ahBound("Away (+0.5)"), ahMap)).toBeNull();
    expect(boundMarketMismatch(ahBound("Away (-0.5)"), ahMap)).toMatch(/outcome/);
    // a band is checked against the live band outcome too
    const band: SafetyMapping = {
      sportyMarket: "Goal Bounds",
      sportySelection: "Away 1-3+",
      exact: { market: "Goal Bounds - Away", band: { lo: 1, hi: 3 } },
    };
    const wrongBand: SafetyBoundLeg = {
      ...base,
      selectionLabel: "0",
      sportyMarket: "Goal Bounds",
      boundMarket: "Goal Bounds - Away",
    };
    expect(boundMarketMismatch(wrongBand, band)).toMatch(/band/);
  });

  it("a directive leg whose booker-reported bind differs from book_as is dropped (WRONG MARKET BOUND)", async () => {
    const pool = [leg("1", { bookAs: AH }), leg("2")];
    const h = harness({ pool });
    const book0 = h.deps.book;
    h.deps.book = async (legs) => {
      const out = await book0(legs);
      return {
        ...out,
        bookedLegs: out.bookedLegs.map((bl) =>
          bl.pick.eventId === "sr:match:1"
            ? {
                ...bound({ boundOutcome: "Away (-0.5)", boundSpecifier: "hcp=0.5" }),
                pick: bl.pick,
              }
            : bl
        ),
      };
    };
    // the pre-book re-price resolves the leg's bookAs (no label mapping)
    const targets: Array<{ bookAs?: BookAsIntent }> = [];
    const resolve0 = h.deps.resolveLive;
    h.deps.resolveLive = (d, t) => {
      targets.push(t);
      return resolve0(d, t);
    };
    const res = await bookSlipWithSafety([pool[0]] as Leg[], h.deps, PARAMS);
    expect(targets[0]?.bookAs).toEqual(AH);
    expect(res.drops[0]).toMatchObject({ reason: "WRONG MARKET BOUND", eventId: "sr:match:1" });
    expect(res.drops[0]?.detail).toContain('specifier "hcp=0.5" bound, "hcp=-0.5" intended');
    expect(res.outcome?.code).toBe("CODE2");
  });
});

describe("REAL booker end to end (mocked HTTP): exact bind + verification", () => {
  const EVENT = "sr:match:777001";
  const KO = Date.parse("2099-01-01T18:00:00Z");
  const marketsFull = [
    {
      id: "16",
      name: "Handicap",
      specifier: "hcp=-0.5",
      outcomes: [
        { id: "1714", desc: "Home (-0.5)", odds: "2.10" },
        { id: "1715", desc: "Away (+0.5)", odds: "1.75" },
      ],
    },
    {
      id: "16",
      name: "Handicap",
      specifier: "hcp=0.5",
      outcomes: [
        { id: "1714", desc: "Home (+0.5)", odds: "1.40" },
        { id: "1715", desc: "Away (-0.5)", odds: "2.90" },
      ],
    },
    {
      id: "62",
      name: "2nd Half - Double Chance",
      specifier: "",
      outcomes: [
        { id: "9", desc: "Home or Draw", odds: "1.30" },
        { id: "10", desc: "Home or Away", odds: "1.45" },
      ],
    },
    {
      id: "60",
      name: "2nd Half - 1X2",
      specifier: "",
      outcomes: [{ id: "2", desc: "Draw", odds: "2.30" }],
    },
    {
      id: "19",
      name: "Home O/U",
      desc: "Roma Over/Under",
      specifier: "total=2.5",
      outcomes: [{ id: "12", desc: "Over 2.5", odds: "3.10" }],
    },
    {
      id: "450001",
      name: "Goal Bounds",
      specifier: "",
      outcomes: [{ id: "2", desc: "3-5+", odds: "1.85" }],
    },
    {
      id: "450003",
      name: "Goal Bounds - Away",
      specifier: "",
      outcomes: [{ id: "2", desc: "1-3+", odds: "1.33" }],
    },
  ];
  const BOOK: Array<[BookAsIntent, number]> = [
    [{ market_name: "Handicap", specifier: "hcp=-0.5", selection_desc: "Away (+0.5)" }, 1.75],
    [
      { market_name: "2nd Half - Double Chance", specifier: "", selection_desc: "Home or Away" },
      1.45,
    ],
    [{ market_name: "2nd Half - 1X2", specifier: "", selection_desc: "Draw" }, 2.3],
    [{ market_name: "Home O/U", specifier: "total=2.5", selection_desc: "Over 2.5" }, 3.1],
    [{ market_name: "Goal Bounds", specifier: "", selection_desc: "3-5+" }, 1.85],
    [{ market_name: "Goal Bounds - Away", specifier: "", selection_desc: "1-3+" }, 1.33],
  ];
  const legsOf = (n: number): Leg[] =>
    BOOK.slice(0, n).map(([bookAs, odds], i) => ({
      fixture: `Roma v Inter${i}`,
      eventId: `${EVENT}${i}`,
      market: `${bookAs.market_name} | ${bookAs.selection_desc}`,
      marketType: `t${i}`,
      odds,
      kickoffUtc: "2099-01-01T18:00:00Z",
      bookAs,
    }));

  let posted: Array<{ selections: Array<Record<string, unknown>> }> = [];
  let eventFetches = 0;
  /** Which calls to the event endpoint (1-based) see a book WITHOUT the markets. */
  let emptyOnFetch: (n: number) => boolean = () => false;

  beforeEach(() => {
    posted = [];
    eventFetches = 0;
    emptyOnFetch = () => false;
    vi.spyOn(process.stderr, "write").mockImplementation(() => true);
    vi.spyOn(process.stdout, "write").mockImplementation(() => true);
    const ok = (body: unknown) => ({ ok: true, status: 200, json: async () => body });
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        if (String(url).includes("/orders/share")) {
          posted.push(JSON.parse(String(init?.body)));
          return ok({ bizCode: 10000, data: { shareCode: `REAL${posted.length}` } });
        }
        eventFetches += 1;
        const id = new URL(String(url)).searchParams.get("eventId") ?? "";
        return ok({
          bizCode: 10000,
          data: {
            eventId: id,
            gameId: "1",
            estimateStartTime: KO,
            markets: emptyOnFetch(eventFetches) ? [] : marketsFull,
          },
        });
      })
    );
  });
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  const realDeps = async (pool: Leg[]): Promise<SlipSafetyDeps<Leg, unknown>> => {
    const booking = await import("@oracle/booking");
    return {
      fetchEventData: booking.fetchEventData,
      mapMarket: (m, s) => booking.mapMarket(m, s),
      resolveLive: (data, target) => {
        const r = booking.resolveSelection(data as never, target as never);
        return r.matched
          ? { matched: true, liveOdds: r.selection.odds, suspended: false }
          : { matched: false, liveOdds: null, suspended: r.unmatched.reason === "suspended" };
      },
      book: async (legs) => {
        const out = await booking.bookAccumulator(
          legs.map((l) => ({
            home: "Roma",
            away: l.fixture.split(" v ")[1] ?? "",
            league: "Serie A",
            kickoff: l.kickoffUtc ?? "",
            market: l.market,
            side: null,
            odds: l.odds,
            stakePct: 0,
            confidence: 0,
            tier: "qualified" as const,
            eventId: l.eventId,
            ...(l.bookAs ? { bookAs: l.bookAs } : {}),
          }))
        );
        return { code: out.code, bookedLegs: out.bookedLegs, unmatched: out.unmatched, raw: out };
      },
      rebuild: (bl) => pool.filter((l) => !bl.has(l.eventId) && !bl.has(l.fixture)),
      log: () => {},
    };
  };

  it("binds every directive shape exactly (AH +0.5, 2H DC, 2H 1X2, Home O/U, Goal Bounds match + team) and verifies", async () => {
    const legs = legsOf(6);
    const res = await bookSlipWithSafety(legs, await realDeps(legs), PARAMS);
    expect(res.drops).toEqual([]);
    expect(res.outcome?.code).toBe("REAL1");
    expect(posted[0]?.selections.map((s) => [s.marketId, s.specifier, s.outcomeId])).toEqual([
      ["16", "hcp=-0.5", "1715"],
      ["62", "", "10"],
      ["60", "", "2"],
      ["19", "total=2.5", "12"],
      ["450001", "", "2"],
      ["450003", "", "2"],
    ]);
    for (const bl of res.outcome?.bookedLegs ?? []) expect(bl.boundOutcomeId).toBeDefined();
  });

  it("book_as gone by booking time -> BOOK_AS_NOT_OFFERED at the booker, refilled (no label fallback)", async () => {
    const pool = legsOf(3);
    // fetches 1-2 = the pre-book re-price of legs 0,1; fetch 4 = the booker's fetch of leg 1
    emptyOnFetch = (n) => n === 4;
    const res = await bookSlipWithSafety(pool.slice(0, 2), await realDeps(pool), PARAMS);
    expect(res.drops[0]).toMatchObject({
      eventId: `${EVENT}1`,
      reason: "BOOK_AS_NOT_OFFERED",
      stage: "booked",
    });
    expect(res.outcome?.code).toBe("REAL2");
    expect(posted[1]?.selections.map((s) => s.marketId)).toEqual(["16", "60"]);
  });

  it("book_as not on the live book at re-price -> BOOK_AS_NOT_OFFERED before booking", async () => {
    const pool = legsOf(3);
    emptyOnFetch = (n) => n === 1;
    const res = await bookSlipWithSafety(pool.slice(0, 2), await realDeps(pool), PARAMS);
    expect(res.drops[0]).toMatchObject({
      eventId: `${EVENT}0`,
      reason: "BOOK_AS_NOT_OFFERED",
      stage: "reprice",
    });
    expect(posted).toHaveLength(1);
    expect(posted[0]?.selections.map((s) => s.marketId)).toEqual(["62", "60"]);
  });
});

// ─────────────────────────────────────────────────────────────────────────────
// [§16.11 / proposal #6] Live value re-check at booking.
// Reference numbers below were computed independently in Python from the same
// formula (fair_i = (sqrt(z² + 4(1-z)·π_i²/B) − z) / (2(1-z)), Σ fair = 1); the
// same Python reproduced the engine's own `fair` on 2903 real 2026-10-09
// candidates to 3e-13.
// ─────────────────────────────────────────────────────────────────────────────

describe("shinFair (§16.5)", () => {
  it("two-way symmetric book 1.90 / 1.90: fair 0.5 each, z = B − 1 = 1/19 (hand-computed)", () => {
    // π = 1/1.9 each, B = 2/1.9. fair = 0.5 needs sqrt(z² + 4(1−z)·π²/B) = 1,
    // i.e. z² − (2π)z·… collapses to z = B − 1 = 1/19.
    const r = shinFair([1.9, 1.9]);
    expect(r?.fair[0]).toBeCloseTo(0.5, 10);
    expect(r?.fair[1]).toBeCloseTo(0.5, 10);
    expect(r?.z).toBeCloseTo(1 / 19, 10);
    expect(r?.overround).toBeCloseTo(2 / 1.9, 12);
  });

  it("two-way 1.80 / 2.00 -> 0.5277778 / 0.4722222 (not the proportional 0.5263 / 0.4737)", () => {
    const r = shinFair([1.8, 2.0]);
    expect(r?.fair[0]).toBeCloseTo(0.52777777777, 8);
    expect(r?.fair[1]).toBeCloseTo(0.47222222222, 8);
    expect(r?.z).toBeCloseTo(0.0555646, 6);
    expect((r?.fair[0] ?? 0) + (r?.fair[1] ?? 0)).toBeCloseTo(1, 10);
    // the formula itself, plugged back in by hand:
    const z = r?.z ?? 0;
    const B = 1 / 1.8 + 1 / 2.0;
    const f0 = (Math.sqrt(z * z + (4 * (1 - z) * (1 / 1.8) ** 2) / B) - z) / (2 * (1 - z));
    expect(f0).toBeCloseTo(r?.fair[0] ?? 0, 12);
  });

  it("three-way symmetric 2.85 x3: 1/3 each, z = (B − 1)/2 (hand-computed)", () => {
    const r = shinFair([2.85, 2.85, 2.85]);
    for (const f of r?.fair ?? []) expect(f).toBeCloseTo(1 / 3, 10);
    expect(r?.z).toBeCloseTo((3 / 2.85 - 1) / 2, 10);
  });

  it("three-way 2.50 / 3.20 / 2.90 -> 0.3802208 / 0.2939563 / 0.3258229", () => {
    const r = shinFair([2.5, 3.2, 2.9]);
    expect(r?.fair[0]).toBeCloseTo(0.38022083810674706, 9);
    expect(r?.fair[1]).toBeCloseTo(0.293956289211942, 9);
    expect(r?.fair[2]).toBeCloseTo(0.3258228726808926, 9);
    expect(r?.z).toBeCloseTo(0.028673617, 8);
  });

  it("a book with no overround is de-vigged proportionally (z = 0)", () => {
    const r = shinFair([2.1, 2.1]);
    expect(r?.z).toBe(0);
    expect(r?.fair).toEqual([0.5, 0.5]);
    const t = shinFair([2.0, 4.0, 4.0]); // Σπ = 1 exactly
    expect(t?.fair).toEqual([0.5, 0.25, 0.25]);
  });

  it("refuses a book it cannot de-vig (one outcome, or a price not above 1)", () => {
    expect(shinFair([1.9])).toBeNull();
    expect(shinFair([1.9, 1.0])).toBeNull();
    expect(shinFair([1.9, Number.NaN])).toBeNull();
  });
});

describe("benterC / evGateOf (§16.6)", () => {
  it("c = p^a f^b / (p^a f^b + (1-p)^a (1-f)^b); alpha = beta = 0.5 at p 0.6, f 0.5 -> 0.55051", () => {
    expect(benterC(0.6, 0.5, 0.5, 0.5)).toBeCloseTo(0.5505102572168219, 12);
    expect(benterC(0.6, 0.5, 0.7, 0.3)).toBeCloseTo(0.5704838641764751, 12);
    expect(benterC(0, 0.5, 0.5, 0.5)).toBeNull();
    expect(benterC(0.6, 1, 0.5, 0.5)).toBeNull();
  });
  it("EV_gate = c(1-Q)o + Q - 1", () => {
    expect(evGateOf(0.5, 0, 2.2)).toBeCloseTo(0.1, 12);
    expect(evGateOf(0.4827648762582534, 0.23406951643076818, 2.15)).toBeCloseTo(
      0.029062836944625525,
      12
    );
  });
});

const PV = PARAMS.liveValue as NonNullable<typeof PARAMS.liveValue>;
const OVER25: BookAsIntent = {
  market_name: "Over/Under",
  specifier: "total=2.5",
  selection_desc: "Over 2.5",
};
const ouMarket = (over: string, under: string, spec = "total=2.5") => ({
  id: "18",
  name: "Over/Under",
  desc: "Over/Under",
  specifier: spec,
  outcomes: [
    { id: "12", desc: `Over ${spec.slice(6)}`, odds: over },
    { id: "13", desc: `Under ${spec.slice(6)}`, odds: under },
  ],
});
const x1x2 = (name: string, h: string, d: string, a: string) => ({
  id: "1",
  name,
  desc: name,
  specifier: null,
  outcomes: [
    { id: "1", desc: "Home", odds: h },
    { id: "2", desc: "Draw", odds: d },
    { id: "3", desc: "Away", odds: a },
  ],
});

describe("liveFairOf — which live book each market is de-vigged on", () => {
  it("two-way O/U: Shin on the leg's own pair", () => {
    const r = liveFairOf({ markets: [ouMarket("2.05", "1.83")] }, OVER25, PV);
    expect(r.method).toBe("two_way_shin");
    expect(r.fair).toBeCloseTo(0.4706783953085032, 9);
  });

  it("AH rung: two-way Shin per rung (engine's own fair 0.44186 for Away +1 @ 2.15 / Home -1 @ 1.72)", () => {
    const ah: BookAsIntent = {
      market_name: "Handicap",
      specifier: "hcp=-1",
      selection_desc: "Away (+1.0)",
    };
    const mk = {
      name: "Handicap",
      desc: "Handicap",
      specifier: "hcp=-1",
      outcomes: [
        { desc: "Home (-1.0)", odds: "1.72" },
        { desc: "Away (+1.0)", odds: "2.15" },
      ],
    };
    expect(liveFairOf({ markets: [mk] }, ah, PV).fair).toBeCloseTo(0.4418604651163537, 9);
  });

  it("Double Chance = sum of the two Shin 1X2 outcomes (1X2 offered), else the sum-2 rule", () => {
    const dcBook = {
      name: "Double Chance",
      desc: "Double Chance",
      specifier: null,
      outcomes: [
        { desc: "Home or Draw", odds: "1.49" },
        { desc: "Home or Away", odds: "1.35" },
        { desc: "Draw or Away", odds: "1.43" },
      ],
    };
    const dc: BookAsIntent = {
      market_name: "Double Chance",
      specifier: "",
      selection_desc: "Home or Draw",
    };
    const withOneX2 = liveFairOf(
      { markets: [dcBook, x1x2("1X2", "2.90", "3.34", "2.66")] },
      dc,
      PV
    );
    expect(withOneX2.method).toBe("dc_from_1x2");
    expect(withOneX2.fair).toBeCloseTo(0.6309629863897481, 9); // 0.33808044 + 0.29288254
    const alone = liveFairOf({ markets: [dcBook] }, dc, PV);
    expect(alone.method).toBe("dc_sum2");
    expect(alone.fair).toBeCloseTo(0.6357962685461163, 9); // 2·(1/1.49)/Σ(1/o)
  });

  it("2nd Half Double Chance reads the 2nd Half 1X2 book", () => {
    const dc2: BookAsIntent = {
      market_name: "2nd Half - Double Chance",
      specifier: "",
      selection_desc: "Draw or Away",
    };
    const dcBook = {
      name: "2nd Half - Double Chance",
      desc: "2nd Half - Double Chance",
      specifier: null,
      outcomes: [
        { desc: "Home or Draw", odds: "1.30" },
        { desc: "Home or Away", odds: "1.40" },
        { desc: "Draw or Away", odds: "1.80" },
      ],
    };
    const r = liveFairOf(
      { markets: [dcBook, x1x2("2nd Half - 1X2", "2.40", "2.30", "3.60")] },
      dc2,
      PV
    );
    expect(r.method).toBe("dc_from_1x2");
    const s = shinFair([2.4, 2.3, 3.6]);
    expect(r.fair).toBeCloseTo((s?.fair[1] ?? 0) + (s?.fair[2] ?? 0), 12);
  });

  it("Goal Bounds 3-5+ uses its Over/Under 2.5 pair, else its complement 0-2", () => {
    const gbBook = {
      name: "Goal Bounds",
      desc: "Goal Bounds",
      specifier: null,
      outcomes: [
        { desc: "0-2", odds: "1.74" },
        { desc: "3-5+", odds: "1.98" },
      ],
    };
    const gb: BookAsIntent = { market_name: "Goal Bounds", specifier: "", selection_desc: "3-5+" };
    const viaOu = liveFairOf({ markets: [gbBook, ouMarket("2.05", "1.83")] }, gb, PV);
    expect(viaOu.method).toBe("goal_bounds_via_ou");
    expect(viaOu.fair).toBeCloseTo(0.4706783953085032, 9);
    const viaComp = liveFairOf({ markets: [gbBook] }, gb, PV);
    expect(viaComp.method).toBe("goal_bounds_complement");
    expect(viaComp.fair).toBeCloseTo(0.465168930686092, 9);
  });

  it("an unknown band / missing market / overlapping book gives no fair (the leg is then kept)", () => {
    const gb: BookAsIntent = { market_name: "Goal Bounds", specifier: "", selection_desc: "2-3" };
    expect(liveFairOf({ markets: [] }, gb, PV).fair).toBeNull();
    expect(
      liveFairOf({ markets: [ouMarket("2", "2")] }, { ...OVER25, specifier: "total=3.5" }, PV).fair
    ).toBeNull();
    const many = {
      name: "Goal Bounds",
      desc: "Goal Bounds",
      specifier: null,
      outcomes: ["0-2", "0-3", "1-3", "2-3", "3-5+"].map((d) => ({ desc: d, odds: "1.40" })),
    };
    expect(liveFairOf({ markets: [many] }, gb, PV).fair).toBeNull();
  });
});

describe("liveValueVerdict — numbers", () => {
  it("keeps: p 0.56 on a 1.90 / 1.90 book -> fair 0.5, edge 0.06, c 0.53011, EV_gate +0.0072", () => {
    const v = liveValueVerdict(
      { modelProb: 0.56 },
      { markets: [ouMarket("1.90", "1.90")] },
      OVER25,
      1.9,
      PV
    );
    expect(v.kind).toBe("ok");
    if (v.kind !== "ok") return;
    expect(v.value.fairLive).toBeCloseTo(0.5, 10);
    expect(v.value.edgeLive).toBeCloseTo(0.06, 10);
    expect(v.value.cLive).toBeCloseTo(0.5301087846697597, 10);
    expect(v.value.evGateLive).toBeCloseTo(0.007206690872543442, 10);
  });

  it("a push-capable leg: Q enters the gate (Away +1 @ 2.15, p 0.5239, Q 0.2341 -> EV_gate +0.02906, the engine's number)", () => {
    const ah: BookAsIntent = {
      market_name: "Handicap",
      specifier: "hcp=-1",
      selection_desc: "Away (+1.0)",
    };
    const mk = {
      name: "Handicap",
      desc: "Handicap",
      specifier: "hcp=-1",
      outcomes: [
        { desc: "Home (-1.0)", odds: "1.72" },
        { desc: "Away (+1.0)", odds: "2.15" },
      ],
    };
    const v = liveValueVerdict(
      { modelProb: 0.5239015719243394, pushProb: 0.23406951643076818 },
      { markets: [mk] },
      ah,
      2.15,
      PV
    );
    expect(v.kind).toBe("ok");
    if (v.kind === "ok") expect(v.value.evGateLive).toBeCloseTo(0.029062836944625525, 9);
  });
});

describe("bookSlipWithSafety — LIVE_VALUE_GONE (§16.11)", () => {
  /** A directive leg: carries book_as + p (and optional Q). */
  const vleg = (id: string, over: Partial<Leg> = {}): Leg => ({
    ...leg(id),
    bookAs: OVER25,
    modelProb: 0.56,
    ...over,
  });
  /** The fake booker reports the exact bind the leg asked for. */
  const withBind = (h: Harness): Harness => {
    const book0 = h.deps.book;
    h.deps.book = async (legs) => {
      const out = await book0(legs);
      return {
        ...out,
        bookedLegs: out.bookedLegs.map((bl) => {
          const l = legs.find((x) => x.eventId === bl.pick.eventId);
          return l?.bookAs
            ? {
                ...bl,
                boundMarket: l.bookAs.market_name,
                boundSpecifier: l.bookAs.specifier,
                boundOutcome: l.bookAs.selection_desc,
              }
            : bl;
        }),
      };
    };
    return h;
  };
  const live = (over: string, under: string, price = Number.parseFloat(over)): LiveEvent => ({
    live: price,
    markets: [ouMarket(over, under)],
  });

  it("keeps a leg whose live value still clears (edge 0.06, EV_gate +0.0072)", async () => {
    const legs = [vleg("1")];
    const h = withBind(harness({ pool: legs, live: { "sr:match:1": live("1.90", "1.90") } }));
    const res = await bookSlipWithSafety(legs, h.deps, PARAMS);
    expect(res.drops).toEqual([]);
    expect(h.booked).toHaveLength(1);
    expect(res.outcome?.code).toBe("CODE1");
  });

  it("drops LIVE_VALUE_GONE when the margin widened and EV_gate < 0 (edge still 0.091), logging the numbers", async () => {
    const legs = [vleg("1")];
    const h = withBind(harness({ pool: legs, live: { "sr:match:1": live("1.90", "1.70") } }));
    const res = await bookSlipWithSafety(legs, h.deps, PARAMS);
    expect(res.drops).toHaveLength(1);
    expect(res.drops[0]).toMatchObject({
      reason: "LIVE_VALUE_GONE",
      stage: "reprice",
      eventId: "sr:match:1",
      staleOdds: 1.9,
      liveOdds: 1.9,
    });
    expect(res.drops[0]?.liveValue?.fairLive).toBeCloseTo(0.469040247678089, 9);
    expect(res.drops[0]?.liveValue?.evGateLive).toBeCloseTo(-0.02218140677232827, 9);
    expect(res.drops[0]?.detail).toContain("EV_gate_live -0.0222 < ev_min 0");
    expect(res.drops[0]?.detail).not.toContain("edge_live");
    const line = h.logs.find((l) => l.includes("LIVE_VALUE_GONE"));
    expect(line).toContain("fair_live 0.4690");
    expect(line).toContain("c_live 0.5146");
  });

  it("drops on the edge alone: no-overround 2.10 / 2.10 book (proportional fair 0.5), p 0.52 -> edge 0.02 < 0.03 while EV_gate is +0.071", async () => {
    const legs = [vleg("1", { odds: 2.1, modelProb: 0.52 })];
    const h = withBind(harness({ pool: legs, live: { "sr:match:1": live("2.10", "2.10") } }));
    const res = await bookSlipWithSafety(legs, h.deps, PARAMS);
    expect(res.drops[0]).toMatchObject({ reason: "LIVE_VALUE_GONE" });
    expect(res.drops[0]?.detail).toContain("edge_live 0.0200 < edge_min 0.03");
    expect(res.drops[0]?.detail).not.toContain("EV_gate_live");
    expect(res.drops[0]?.liveValue?.evGateLive).toBeCloseTo(0.07100840672672759, 9);
  });

  it("keeps a leg whose live book is missing / unknown, with a log line (never deletes on no evidence)", async () => {
    const legs = [vleg("1"), vleg("2"), vleg("3", { modelProb: null })];
    const h = withBind(
      harness({
        pool: legs,
        live: {
          "sr:match:1": { live: 1.9 }, // no market list at all
          "sr:match:2": { live: 1.9, markets: [ouMarket("1.90", "1.90", "total=3.5")] }, // wrong line
          "sr:match:3": live("1.90", "1.70"), // book fine, but the leg has no p
        },
      })
    );
    const res = await bookSlipWithSafety(legs, h.deps, PARAMS);
    expect(res.drops).toEqual([]);
    expect(h.booked[0]).toEqual(legs);
    expect(h.logs.filter((l) => l.includes("LIVE_VALUE skipped"))).toHaveLength(3);
    expect(h.logs.some((l) => l.includes("market not on the live book"))).toBe(true);
    expect(h.logs.some((l) => l.includes("no model probability"))).toBe(true);
  });

  it("legacy (label-mapped) legs have no book_as and are never value-checked", async () => {
    const legs = [leg("1", { modelProb: 0.56 })];
    const h = harness({ pool: legs, live: { "sr:match:1": live("1.90", "1.70") } });
    const res = await bookSlipWithSafety(legs, h.deps, PARAMS);
    expect(res.drops).toEqual([]);
  });

  it("refills after LIVE_VALUE_GONE: the next-ranked leg takes the place and the slip books in round 2", async () => {
    const pool = [vleg("1"), vleg("2"), vleg("3")];
    const h = withBind(
      harness({
        pool,
        limit: 2,
        live: {
          "sr:match:1": live("1.90", "1.70"), // value gone
          "sr:match:2": live("1.90", "1.90"),
          "sr:match:3": live("1.90", "1.90"),
        },
      })
    );
    const res = await bookSlipWithSafety(pool.slice(0, 2), h.deps, PARAMS);
    expect(res.drops.map((d) => [d.eventId, d.reason])).toEqual([
      ["sr:match:1", "LIVE_VALUE_GONE"],
    ]);
    expect(h.rebuilds[0]?.has("sr:match:1")).toBe(true);
    expect(h.booked).toHaveLength(1);
    expect(h.booked[0]?.map((l) => l.eventId)).toEqual(["sr:match:2", "sr:match:3"]);
    expect(res.rounds).toBe(2);
    expect(res.outcome?.code).toBe("CODE1");
    expect(res.exhausted).toBe(false);
  });

  it("the price rules still run first: a >4% fall is ODDS_DRIFT, not LIVE_VALUE_GONE", async () => {
    const legs = [vleg("1")];
    const h = withBind(harness({ pool: legs, live: { "sr:match:1": live("1.70", "2.10", 1.7) } }));
    const res = await bookSlipWithSafety(legs, h.deps, PARAMS);
    expect(res.drops[0]?.reason).toBe("ODDS_DRIFT");
  });
});

describe("bookSlipWithSafety — price guard on Core legs (sharp plan step 2)", () => {
  const cleg = (id: string, over: Partial<Leg> = {}): Leg => ({
    ...leg(id),
    bookAs: OVER25,
    fairOdds: 1.95,
    ...over,
  });
  const withBind = (h: Harness): Harness => {
    const book0 = h.deps.book;
    h.deps.book = async (legs) => {
      const out = await book0(legs);
      return {
        ...out,
        bookedLegs: out.bookedLegs.map((bl) => {
          const l = legs.find((x) => x.eventId === bl.pick.eventId);
          return l?.bookAs
            ? {
                ...bl,
                boundMarket: l.bookAs.market_name,
                boundSpecifier: l.bookAs.specifier,
                boundOutcome: l.bookAs.selection_desc,
              }
            : bl;
        }),
      };
    };
    return h;
  };
  const live = (price: number): LiveEvent => ({
    live: price,
    markets: [ouMarket(String(price), "1.90")],
  });

  it("drops a Core leg priced under its fair odds when the guard is on, with the reason", async () => {
    const legs = [cleg("1", { skipPriceGuard: true })];
    const h = withBind(harness({ pool: legs, live: { "sr:match:1": live(1.9) } }));
    const res = await bookSlipWithSafety(legs, h.deps, { ...PARAMS, priceGuard: "on" });
    expect(res.drops).toHaveLength(1);
    expect(res.drops[0]).toMatchObject({ reason: "PRICE_BELOW_FAIR", liveOdds: 1.9 });
    expect(res.drops[0]?.detail).toContain("under the fair odds 1.95");
  });

  it("only logs in log mode (the default) and keeps the leg", async () => {
    const legs = [cleg("1", { skipPriceGuard: true })];
    const h = withBind(harness({ pool: legs, live: { "sr:match:1": live(1.9) } }));
    const res = await bookSlipWithSafety(legs, h.deps, { ...PARAMS, priceGuard: "log" });
    expect(res.drops).toEqual([]);
    expect(h.logs.some((l) => l.includes("[price-guard] LOG ONLY"))).toBe(true);
    const h2 = withBind(harness({ pool: legs, live: { "sr:match:1": live(1.9) } }));
    expect((await bookSlipWithSafety(legs, h2.deps, PARAMS)).drops).toEqual([]);
  });

  it("ignores fair odds when off, and a leg priced at or over fair odds stays in", async () => {
    const legs = [cleg("1", { skipPriceGuard: true })];
    const off = withBind(harness({ pool: legs, live: { "sr:match:1": live(1.9) } }));
    expect(
      (await bookSlipWithSafety(legs, off.deps, { ...PARAMS, priceGuard: "off" })).drops
    ).toEqual([]);
    const ok = withBind(harness({ pool: legs, live: { "sr:match:1": live(1.95) } }));
    expect(
      (await bookSlipWithSafety(legs, ok.deps, { ...PARAMS, priceGuard: "on" })).drops
    ).toEqual([]);
  });

  it("a Full-slip leg (no fairOdds) is never touched, and the mode parser defaults to log", async () => {
    const legs = [cleg("1", { skipPriceGuard: true, fairOdds: undefined })];
    const h = withBind(harness({ pool: legs, live: { "sr:match:1": live(1.5) } }));
    expect((await bookSlipWithSafety(legs, h.deps, { ...PARAMS, priceGuard: "on" })).drops).toEqual(
      []
    );
    expect(priceGuardMode(undefined)).toBe("log");
    expect(priceGuardMode(" ON ")).toBe("on");
    expect(priceGuardMode("off")).toBe("off");
    expect(priceGuardMode("banana")).toBe("log");
  });
});

describe("bookSlipWithSafety — v6 drift guard (v7 phase 1)", () => {
  const dleg = (id: string, over: Partial<Leg> = {}): Leg => ({
    ...leg(id),
    skipPriceGuard: true,
    driftGuard: true,
    ...over,
  });
  const at = (ratio: number): LiveEvent => ({ live: +(1.9 * ratio).toFixed(4) });

  it("drops a driftGuard leg live at 0.95x (ODDS_DRIFT) and refills from the next-ranked leg", async () => {
    const legs = [dleg("1"), dleg("2")];
    const h = harness({ pool: legs, limit: 1, live: { "sr:match:1": at(0.95) } });
    const res = await bookSlipWithSafety([legs[0] as Leg], h.deps, PARAMS);
    expect(res.drops[0]).toMatchObject({ reason: "ODDS_DRIFT", stage: "reprice" });
    expect(res.legs.map((l) => l.eventId)).toEqual(["sr:match:2"]);
  });

  it("keeps a driftGuard leg live at 0.97x", async () => {
    const legs = [dleg("1")];
    const h = harness({ pool: legs, live: { "sr:match:1": at(0.97) } });
    const res = await bookSlipWithSafety(legs, h.deps, PARAMS);
    expect(res.drops).toEqual([]);
  });

  it("a skipPriceGuard-only leg at 0.90x is still kept (legacy seven-slip behaviour)", async () => {
    const legs = [dleg("1", { driftGuard: undefined })];
    const h = harness({ pool: legs, live: { "sr:match:1": at(0.9) } });
    const res = await bookSlipWithSafety(legs, h.deps, PARAMS);
    expect(res.drops).toEqual([]);
  });

  it("flags a driftGuard leg bound below 0.96x after booking and refills", async () => {
    const legs = [dleg("1"), dleg("2")];
    const h = harness({
      pool: legs,
      limit: 1,
      bound: (l) => (l.eventId === "sr:match:1" ? { boundOdds: 1.9 * 0.9 } : null),
    });
    const res = await bookSlipWithSafety([legs[0] as Leg], h.deps, PARAMS);
    expect(res.drops[0]).toMatchObject({ reason: "ODDS_DRIFT", stage: "booked" });
    expect(res.legs.map((l) => l.eventId)).toEqual(["sr:match:2"]);
  });

  it("fetch fails (leg kept at the snapshot price), then binds at 0.90x: caught post-book", async () => {
    const legs = [dleg("1"), dleg("2")];
    const h = harness({
      pool: legs,
      limit: 1,
      fetchFails: ["sr:match:1"],
      bound: (l) => (l.eventId === "sr:match:1" ? { boundOdds: 1.9 * 0.9 } : null),
    });
    const res = await bookSlipWithSafety([legs[0] as Leg], h.deps, PARAMS);
    expect(res.drops.map((d) => [d.stage, d.reason])).toContainEqual(["booked", "ODDS_DRIFT"]);
  });

  it("a skipPriceGuard-only leg bound at 0.90x is not flagged post-book", async () => {
    const legs = [dleg("1", { driftGuard: undefined })];
    const h = harness({ pool: legs, bound: () => ({ boundOdds: 1.9 * 0.9 }) });
    const res = await bookSlipWithSafety(legs, h.deps, PARAMS);
    expect(res.drops).toEqual([]);
  });
});

describe("loadBookingSafetyParams — Benter (alpha, beta) come from method_state.json when fitted", () => {
  const withState = (state: unknown | null): BookingSafetyParams => {
    const root = mkdtempSync(join(tmpdir(), "oracle-lv-"));
    try {
      mkdirSync(join(root, "contract"), { recursive: true });
      cpSync(
        join(REPO, "contract", "method_params.json"),
        join(root, "contract", "method_params.json")
      );
      if (state != null) {
        writeFileSync(join(root, "contract", "method_state.json"), JSON.stringify(state));
      }
      return loadBookingSafetyParams(root);
    } finally {
      rmSync(root, { recursive: true, force: true });
    }
  };

  it("no state file -> the contract defaults (0.5, 0.5)", () => {
    expect(withState(null).liveValue).toMatchObject({
      alpha: 0.5,
      beta: 0.5,
      benterSource: "default",
    });
  });
  it("fitted with n >= outcomes_min_n (1500) -> the learned values", () => {
    expect(withState({ benter: { alpha: 0.8, beta: 0.35, n: 1500 } }).liveValue).toMatchObject({
      alpha: 0.8,
      beta: 0.35,
      benterSource: "fitted",
    });
  });
  it("under-sampled (n 1499) or malformed -> the defaults", () => {
    expect(withState({ benter: { alpha: 0.8, beta: 0.35, n: 1499 } }).liveValue).toMatchObject({
      alpha: 0.5,
      beta: 0.5,
      benterSource: "default",
    });
    expect(withState({ benter: { alpha: "x", beta: 0.35, n: 5000 } }).liveValue?.alpha).toBe(0.5);
  });
});
