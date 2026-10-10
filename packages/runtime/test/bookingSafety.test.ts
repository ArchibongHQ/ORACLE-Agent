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
import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import {
  applyMarketTypeCap,
  type BookingSafetyParams,
  bookSlipWithSafety,
  boundMarketMismatch,
  loadBookingSafetyParams,
  type SafetyBookOutcome,
  type SafetyLeg,
  type SafetyMapping,
  type SlipSafetyDeps,
} from "../src/reprice.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = resolve(HERE, "..", "..", "..");

const NOW = new Date("2026-10-09T12:00:00Z");
const PARAMS: BookingSafetyParams = loadBookingSafetyParams(REPO);

/** Event data the fakes understand: what the live book currently says. */
interface LiveEvent {
  live?: number;
  offered?: boolean;
  suspended?: boolean;
  estimateStartTime?: number;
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
  bound?: (leg: Leg, round: number) => { sportyMarket?: string; selectionLabel?: string } | null;
  unmatched?: (leg: Leg, round: number) => boolean;
  limit?: number;
}): Harness {
  const fetched: string[] = [];
  const booked: Leg[][] = [];
  const rebuilds: ReadonlySet<string>[] = [];
  const logs: string[] = [];
  const mapping = opts.mapping ?? (() => OVER);
  const deps: SlipSafetyDeps<Leg, string> = {
    now: () => NOW,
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
        });
      }
      return { code: `CODE${round}`, bookedLegs, unmatched, raw: `raw${round}` };
    },
    rebuild: (blacklist) => {
      rebuilds.push(new Set(blacklist));
      const pool = opts.pool.filter((p) => !blacklist.has(p.eventId) && !blacklist.has(p.fixture));
      return pool.slice(0, opts.limit ?? PARAMS.maxPicks);
    },
  };
  return { deps, fetched, booked, rebuilds, logs };
}

describe("loadBookingSafetyParams — constants come from the contract", () => {
  it("matches contract/method_params.json", () => {
    const raw = JSON.parse(readFileSync(join(REPO, "contract", "method_params.json"), "utf8")) as {
      booking: { reprice_min_ratio: number; odds_min: number; max_rounds: number };
      kickoff: { booking_min_minutes: number };
      caps: { max_picks: number; max_same_market_per_slip: number };
    };
    expect(PARAMS).toEqual({
      repriceMinRatio: raw.booking.reprice_min_ratio,
      oddsMin: raw.booking.odds_min,
      bookingMinMinutes: raw.kickoff.booking_min_minutes,
      maxRounds: raw.booking.max_rounds,
      maxSameMarketPerSlip: raw.caps.max_same_market_per_slip,
      maxPicks: raw.caps.max_picks,
    });
    expect(PARAMS.repriceMinRatio).toBe(0.96);
    expect(PARAMS.oddsMin).toBe(1.25);
    expect(PARAMS.bookingMinMinutes).toBe(10);
    expect(PARAMS.maxRounds).toBe(8);
    expect(PARAMS.maxSameMarketPerSlip).toBe(12);
    expect(PARAMS.maxPicks).toBe(39);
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
    expect(res.drops).toHaveLength(1);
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

  it("refills for a leg the booker could not bind, but not during a booker outage", async () => {
    const pool = [leg("1"), leg("2"), leg("3")];
    const partial = harness({
      pool,
      unmatched: (l, round) => round === 1 && l.eventId === "sr:match:1",
    });
    const res = await bookSlipWithSafety([pool[0], pool[1]] as Leg[], partial.deps, PARAMS);
    expect(res.drops[0]?.reason).toBe("UNBOOKABLE");
    expect(partial.booked[1]?.map((l) => l.eventId)).toEqual(["sr:match:2", "sr:match:3"]);

    const outage = harness({ pool, unmatched: () => true });
    const res2 = await bookSlipWithSafety([pool[0], pool[1]] as Leg[], outage.deps, PARAMS);
    expect(outage.booked).toHaveLength(1);
    expect(res2.drops).toEqual([]);
    expect(res2.rounds).toBe(1);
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
