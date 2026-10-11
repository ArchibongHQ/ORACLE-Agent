/** [Phase 6 R8] The live re-price: price moves between scrape and booking must
 *  not turn a +EV row into a silently-booked −EV one.
 *
 *  Laws pinned here:
 *  - a row whose LIVE EV falls below the track floor is dropped, with a reason;
 *  - a suspended market is dropped;
 *  - a fetch failure KEEPS the row (flagged stale) — a network blip must not
 *    delete picks, and must not make a replay non-deterministic;
 *  - supported/lean rows are measured but never dropped (negative EV defines
 *    the lean tier; the booking step still applies its own per-leg rule).
 */
import { describe, expect, it } from "vitest";
import {
  directiveWinOrPushProb,
  emptyRepriceCensus,
  type RepriceDeps,
  repriceBoardRows,
  resolveRepriceMode,
} from "../src/reprice.js";

const deps = (overrides: Partial<RepriceDeps> = {}): RepriceDeps => ({
  fetchEventData: async () => ({ data: { markets: [] }, reason: null }),
  resolveLive: () => ({ matched: true, liveOdds: 2.0, suspended: false }),
  mapMarket: () => ({ family: "goals_ou", line: 2.5 }),
  evFloorFor: () => 0.02,
  pushAwareEv: (p, pi, odds) => (pi == null ? p * odds - 1 : (p - pi) * odds + pi - 1),
  pushProbOf: () => null,
  isPushCapableMarketType: () => false,
  ...overrides,
});

describe("reprice — mode flag", () => {
  it("defaults on, off is explicit", () => {
    expect(resolveRepriceMode("off")).toBe("off");
    expect(resolveRepriceMode("ON")).toBe("on");
    expect(resolveRepriceMode("nonsense")).toBe("on");
  });
});

describe("reprice — the floor drops measured losers", () => {
  it("drops a row whose live EV falls under the floor, with a reason", async () => {
    const { rows, census } = await repriceBoardRows(
      [
        {
          eventId: "sr:match:1",
          market: "Over 2.5 Goals",
          marketType: "over25",
          odds: 2.1,
          pShip: 0.58,
          track: "value",
        },
      ],
      deps({
        resolveLive: () => ({ matched: true, liveOdds: 1.5, suspended: false }),
        // p·live − 1 = 0.58·1.5 − 1 = −0.13 < floor 0.02 → dropped.
      })
    );
    expect(rows).toHaveLength(0);
    expect(census.dropped).toHaveLength(1);
    expect(census.dropped[0]!.reason).toMatch(/below the value floor/);
    expect(census.dropped[0]!.liveOdds).toBe(1.5);
    expect(census.dropped[0]!.scrapeOdds).toBe(2.1);
  });

  it("keeps a row whose live EV still clears the floor, stamping the live price", async () => {
    const { rows, census } = await repriceBoardRows(
      [
        {
          eventId: "sr:match:1",
          market: "Over 2.5 Goals",
          marketType: "over25",
          odds: 2.1,
          pShip: 0.58,
          track: "value",
        },
      ],
      deps({
        resolveLive: () => ({ matched: true, liveOdds: 2.0, suspended: false }),
        // 0.58·2.0 − 1 = +0.16 ≥ 0.02 → kept.
      })
    );
    expect(rows).toHaveLength(1);
    expect(rows[0]!.liveOdds).toBe(2.0);
    expect(rows[0]!.evLive).toBeCloseTo(0.16, 9);
    expect(census.kept).toBe(1);
  });

  it("drops a suspended market", async () => {
    const { rows, census } = await repriceBoardRows(
      [
        {
          eventId: "sr:match:1",
          market: "Over 2.5 Goals",
          marketType: "over25",
          odds: 2.1,
          pShip: 0.58,
          track: "value",
        },
      ],
      deps({ resolveLive: () => ({ matched: false, liveOdds: null, suspended: true }) })
    );
    expect(rows).toHaveLength(0);
    expect(census.dropped[0]!.reason).toMatch(/suspended/);
  });
});

describe("reprice — failure keeps the row", () => {
  it("a fetch failure keeps the row flagged stale, never dropped", async () => {
    const { rows, census } = await repriceBoardRows(
      [
        {
          eventId: "sr:match:9",
          market: "Over 2.5 Goals",
          marketType: "over25",
          odds: 2.1,
          pShip: 0.58,
          track: "value",
        },
      ],
      deps({ fetchEventData: async () => ({ data: null, reason: "timeout" }) })
    );
    expect(rows).toHaveLength(1);
    expect(rows[0]!.repriceFailed).toBe(true);
    expect(rows[0]!.liveOdds).toBe(2.1); // scrape price stands in
    expect(census.fetchFailed).toHaveLength(1);
    expect(census.dropped).toHaveLength(0);
  });

  it("a throwing fetcher keeps the row too", async () => {
    const { rows, census } = await repriceBoardRows(
      [{ eventId: "sr:match:9", market: "X", odds: 2.0, pShip: 0.6, track: "value" }],
      deps({
        fetchEventData: async () => {
          throw new Error("boom");
        },
      })
    );
    expect(rows).toHaveLength(1);
    expect(census.fetchFailed[0]!.reason).toBe("boom");
  });

  it("a row with no eventId is skipped, kept and counted", async () => {
    const { rows, census } = await repriceBoardRows(
      [{ market: "X", odds: 2.0, pShip: 0.6, track: "value" }],
      deps({
        fetchEventData: async () => {
          throw new Error("must not be called");
        },
      })
    );
    expect(rows).toHaveLength(1);
    expect(rows[0]!.repriceSkipped).toBe(true);
    expect(census.skipped).toBe(1);
  });
});

describe("reprice — review tiers are measured, never dropped", () => {
  it("a lean row below the floor is kept with its drift measured", async () => {
    const { rows, census } = await repriceBoardRows(
      [
        {
          eventId: "sr:match:3",
          market: "Over 2.5 Goals",
          marketType: "over25",
          odds: 1.9,
          pShip: 0.5,
          track: "lean",
        },
      ],
      deps({
        resolveLive: () => ({ matched: true, liveOdds: 1.7, suspended: false }),
      })
    );
    expect(rows).toHaveLength(1);
    expect(rows[0]!.evLive).toBeLessThan(0);
    expect(census.dropped).toHaveLength(0);
  });
});

describe("reprice — directive rows ship p conditional on no push (audit 2026-10-12)", () => {
  // SV Babelsberg v Lokomotive Leipzig, 2026-10-11, Draw No Bet Home: the method's
  // p = P(win | no push) = 0.51631, Q = 0.23772, scrape = live = 2.15, method EV
  // p(1−Q)o + Q − 1 = +0.0839. Fed raw, the re-price read −0.1633 and dropped it.
  const P_COND = 0.5163096058818251;
  const Q = 0.23772094466543806;
  const ODDS = 2.15;
  const METHOD_EV = P_COND * (1 - Q) * ODDS + Q - 1;
  const realPushAware = (p: number, pi: number | null, odds: number) =>
    pi == null ? p * odds - 1 : (p - pi) * odds + pi - 1;
  const row = (pShip: number | null) => ({
    eventId: "sr:match:72406380",
    market: "Draw No Bet Home",
    marketType: "dnb_home",
    odds: ODDS,
    pShip,
    pPush: Q,
    track: "value",
  });
  const d = () =>
    deps({
      resolveLive: () => ({ matched: true, liveOdds: ODDS, suspended: false }),
      pushAwareEv: realPushAware,
      evFloorFor: () => 0.035,
      isPushCapableMarketType: (mt) => mt === "dnb_home",
    });

  it("converts p|no-push to P(win ∪ push) and leaves no-push rows unchanged", () => {
    expect(directiveWinOrPushProb(0.6, 0.25)).toBeCloseTo(0.7, 12);
    expect(directiveWinOrPushProb(0.6, 0)).toBe(0.6);
    expect(directiveWinOrPushProb(0.6, null)).toBe(0.6);
    expect(directiveWinOrPushProb(null, 0.2)).toBeNull();
  });

  it("the raw conditional p reproduces the wrong drop of 2026-10-11", async () => {
    const { rows, census } = await repriceBoardRows([row(P_COND)], d());
    expect(rows).toHaveLength(0);
    expect(census.dropped[0]!.evLive).toBeCloseTo(-0.1633, 3);
  });

  it("the converted p gives the method's EV at the live price and keeps the row", async () => {
    const { rows } = await repriceBoardRows([row(directiveWinOrPushProb(P_COND, Q))], d());
    expect(rows).toHaveLength(1);
    expect(rows[0]!.evLive).toBeCloseTo(METHOD_EV, 12);
    expect(METHOD_EV).toBeCloseTo(0.0839, 4);
  });
});

describe("reprice — push share is recovered, not assumed zero", () => {
  // A DNB leg at p=0.7 (win ∪ push), scrape 1.7, live 1.5, recovered π=0.12:
  //   outright      0.7·1.5 − 1                = +0.050  (clears the 0.02 floor)
  //   push-aware    (0.7−0.12)·1.5 + 0.12 − 1  = −0.010  (drops below it)
  // The gap is 6bp, not the 1bp the first draft of this fixture used: a drop
  // decided by 0.001 is a flake waiting for a float-formatting change, and the
  // asserted value is written as the SAME arithmetic the production code runs
  // rather than a hand-copied literal.
  const P = 0.7;
  const PI = 0.12;
  const SCRAPE = 1.7;
  const LIVE = 1.5;
  const OUTRIGHT_LIVE = P * LIVE - 1;
  const PUSH_AWARE_LIVE = (P - PI) * LIVE + PI - 1;
  const dnb = {
    eventId: "sr:match:5",
    market: "DNB Home",
    marketType: "dnb_home",
    odds: SCRAPE,
    pShip: P,
    evShip: P * SCRAPE - 1 - PI * (SCRAPE - 1),
    track: "value",
  };
  const d = () =>
    deps({
      resolveLive: () => ({ matched: true, liveOdds: LIVE, suspended: false }),
      pushProbOf: () => PI,
      isPushCapableMarketType: (mt) => mt === "dnb_home",
    });
  it("the fixture really does separate the two EV readings", () => {
    // Guards the guard: if these ever stop straddling the 0.02 floor the test
    // below is no longer testing what its name says.
    expect(OUTRIGHT_LIVE).toBeGreaterThan(0.02);
    expect(PUSH_AWARE_LIVE).toBeLessThan(0.02);
  });
  it("drops the DNB leg the outright EV would have kept", async () => {
    const { rows, census } = await repriceBoardRows([dnb], d());
    expect(rows).toHaveLength(0);
    expect(census.dropped).toHaveLength(1);
    expect(census.dropped[0]!.evLive).toBeCloseTo(PUSH_AWARE_LIVE, 9);
    // and it is the push-aware reading, not the outright one, that dropped it
    expect(census.dropped[0]!.evLive).not.toBeCloseTo(OUTRIGHT_LIVE, 3);
  });

  it("an explicit pPush wins over the recovered share", async () => {
    const { rows } = await repriceBoardRows([{ ...dnb, pPush: 0.0 }], {
      ...d(),
      pushAwareEv: (p, pi) => {
        expect(pi).toBe(0.0);
        return p * LIVE - 1;
      },
    });
    expect(rows).toHaveLength(1);
  });

  it("does not fabricate a push share on a market that cannot push", async () => {
    // The push-capability gate: an outright leg whose shipped EV merely sits
    // below `p·odds − 1` must be judged OUTRIGHT. Without the gate, π = 0.12 is
    // recovered from the gap and the row is dropped on a push it cannot have.
    let consulted = false;
    const { rows, census } = await repriceBoardRows(
      [
        {
          eventId: "sr:match:6",
          market: "Over 2.5 Goals",
          marketType: "over25",
          odds: 2.1,
          pShip: 0.58,
          evShip: 0.58 * 2.1 - 1 - 0.12 * (2.1 - 1),
          track: "value",
        },
      ],
      deps({
        resolveLive: () => ({ matched: true, liveOdds: 1.8, suspended: false }),
        pushProbOf: () => 0.12,
        isPushCapableMarketType: (mt) => {
          consulted = true;
          return mt === "dnb_home";
        },
      })
    );
    expect(consulted).toBe(true);
    // outright at 1.8 = 0.58·1.8 − 1 = +0.044 ⇒ KEPT
    expect(rows).toHaveLength(1);
    expect(census.dropped).toHaveLength(0);
    expect(rows[0]!.evLive).toBeCloseTo(0.58 * 1.8 - 1, 9);
  });
});

describe("reprice — census", () => {
  it("starts empty and counts every row exactly once", () => {
    const c = emptyRepriceCensus();
    expect(c).toEqual({ checked: 0, kept: 0, dropped: [], fetchFailed: [], skipped: 0 });
  });
});
