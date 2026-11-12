/**
 * [2026-10-12 review of PR #184] Regression tests for the confirmed booking
 * defects F1-F6 and F8, built from REAL method-file shapes (small slices copied
 * from `.tmp/adhoc_20261012/engine/{slate,method,verify}_2026-10-12.json`).
 *
 * Plain English: each block reproduces one way the booking step lost or kept a
 * leg wrongly - board rows judged on the wrong test (F1), corner legs that could
 * not be found (F2), verifier slip-leg DROPs ignored (F3), no price check after
 * the bind (F4), an outage retried per slip with no time limit (F5), slip odds
 * windows not re-applied live (F6) and a cap keyed on the wrong field (F8).
 * No network: the live book is built in memory and bound by the REAL resolver.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import {
  bindPick,
  mapMarket,
  type fetchEventData as realFetch,
  resolveSelection,
} from "@oracle/booking";
import { describe, expect, it } from "vitest";
import {
  type BookingSafetyParams,
  bookSlipWithSafety,
  createLiveFetchCache,
  loadBookingSafetyParams,
  REPRICE_BUDGET_EXHAUSTED,
  type RepriceDeps,
  repriceBoardRows,
  resolveRepriceBudgetMs,
  type SafetyBookOutcome,
  type SafetyLeg,
} from "../src/reprice.js";
import { legBookingRules, type MethodFileLike, methodLegIndex } from "../src/slipPolicy.js";
import {
  boardRepriceRow,
  bookDirectiveSlips,
  type DirectiveBookingDeps,
  directiveBindIndex,
  directiveBoardIndex,
  verifierSlipLegDropMap,
} from "../src/top39Pipeline.js";
import { ELEVEN_ROOT } from "./fixtures/elevenRoot.js";

// biome-ignore lint/suspicious/noExplicitAny: loose fixture JSON
type Json = Record<string, any>;
const PARAMS: BookingSafetyParams = loadBookingSafetyParams(ELEVEN_ROOT); // frozen pre-2026-10-15 constants
const NOW = new Date("2026-10-12T09:25:00Z");

/* ── real slices (2026-10-12) ─────────────────────────────────────────────────── */

/** selectedTop39[0] and [1] of slate_2026-10-12.json (fields the re-price reads). */
const BOARD_ROWS: Json[] = [
  {
    eventId: "sr:match:71945304",
    home: "Torino",
    away: "Udinese",
    market: "Home Team Or Over Home or Over 2.5",
    marketType: "home_or_over25",
    bookOdds: 1.54,
    modelProb: 0.6210827876160168,
    marketFair: 0.6119093672284388,
    pShip: 0.6210827876160168,
    evShip: -0.04353250707133416,
    ev: -0.04353250707133416,
    track: "value",
    stakePct: 0,
    pPush: 0,
    kickoffUtc: "2026-10-12T18:45:00Z",
  },
  {
    eventId: "sr:match:72478614",
    home: "Levante",
    away: "Sevilla",
    // the board label of a full-time total is its side alone, not its type_key
    market: "Over 1.5",
    marketType: "over15",
    bookOdds: 1.35,
    modelProb: 0.7417818944081798,
    marketFair: 0.720220220220275,
    pShip: 0.7417818944081798,
    evShip: 0.0014055574510427604,
    ev: 0.0014055574510427604,
    track: "value",
    stakePct: 0.20079392157753714,
    pPush: 0,
    kickoffUtc: "2026-10-12T19:00:00Z",
  },
];

/** The two records' picks, and the corners-only record sr:match:67126802 (pick
 *  null, its CORNERS leg under `corners.candidates`), from method_2026-10-12.json. */
const REAL_METHOD: MethodFileLike & Json = {
  METHOD_VERSION: "2026-10-12.3",
  records: [
    {
      eventId: "sr:match:71945304",
      home: "Torino",
      away: "Udinese",
      league: "Serie A",
      kickoff_utc: "2026-10-12T18:45:00Z",
      labels: { senior: true, goal_rich: true },
      pick: {
        type_key: "Home Team Or Over Home or Over 2.5",
        cat: "Home Team Or Over",
        side: "Home or Over 2.5",
        cap_type: "Home Team Or Over X.5|total=2.5",
        contract_market_type: "home_or_over25",
        market_id: "orh25",
        odds: 1.54,
        fair: 0.6119093672284388,
        p: 0.6210827876160168,
        p_vote: 0.6712890544159884,
        edge_vote: 0.0593796871875496,
        push: 0,
        tier: "STRONG",
        green: ["Season", "Recent5", "xG(real)", "H2H"],
        book_as: {
          market_name: "Home Team Or Over X.5",
          specifier: "total=2.5",
          selection_desc: "Yes",
          odds: 1.54,
        },
      },
      candidates: [],
    },
    {
      eventId: "sr:match:72478614",
      home: "Levante",
      away: "Sevilla",
      league: "LaLiga",
      kickoff_utc: "2026-10-12T19:00:00Z",
      labels: { senior: true, goal_rich: false },
      pick: {
        type_key: "Over/Under Over 1.5",
        cat: "Over/Under",
        side: "Over 1.5",
        cap_type: "Over/Under|total=1.5",
        contract_market_type: "over15",
        market_id: "ou_o15",
        odds: 1.35,
        fair: 0.720220220220275,
        p: 0.7417818944081798,
        p_vote: 0.8424887910670901,
        edge_vote: 0.12226857084681508,
        push: 0,
        tier: "STRONG",
        green: ["Season", "Recent5", "xG(real)", "H2H"],
        book_as: {
          market_name: "Over/Under",
          specifier: "total=1.5",
          selection_desc: "Over 1.5",
          odds: 1.35,
        },
      },
      candidates: [],
    },
    {
      eventId: "sr:match:67126802",
      home: "Malmo",
      away: "Kalmar FF",
      league: "Allsvenskan",
      kickoff_utc: "2026-10-12T17:00:00Z",
      labels: { senior: true, goal_rich: false },
      pick: null,
      candidates: [],
      corners: {
        eligible: true,
        reason: null,
        candidates: [
          {
            market_id: "cor_a_o25",
            cat: "Away Team Total Corners",
            side: "Over 2.5",
            subject: "A",
            line: 2.5,
            type_key: "Away Team Total Corners Over 2.5",
            cap_type: "Away Team Total Corners|total=2.5",
            market_name: "Away Team Total Corners",
            specifier: "total=2.5",
            selection_desc: "Over 2.5",
            book_as: {
              market_name: "Away Team Total Corners",
              specifier: "total=2.5",
              selection_desc: "Over 2.5",
              odds: 1.28,
            },
            odds: 1.28,
            fair: 0.7517361111110737,
            fair_prop: 0.7377049180327869,
            p_raw: 0.8524725929980428,
            p_vote: 0.8524725929980428,
            p: 0.7693825790646682,
            g: 0.10073648188696904,
            ev: -0.015190298797224666,
            green_groups: ["Recent5", "SeasonTable"],
            opposing_groups: [],
            group_share: 1,
            why_not: null,
            qualifies: true,
          },
        ],
      },
    },
  ],
  slips: {
    CORNERS: [
      {
        eventId: "sr:match:67126802",
        type_key: "Away Team Total Corners Over 2.5",
        market_id: "cor_a_o25",
        cap_type: "Away Team Total Corners|total=2.5",
        tier: "STRONG",
        odds: 1.28,
        fair: 0.7517361111110737,
        p: 0.7693825790646682,
        p_vote: 0.8524725929980428,
        g: 0.10073648188696904,
        kickoff_utc: "2026-10-12T17:00:00Z",
      },
    ],
  },
  slips_meta: { CORNERS: { max_legs: 39, legs: 1, book_by_default: true } },
};

/* ── an in-memory SportyBet book ──────────────────────────────────────────────── */

interface Book {
  name: string;
  specifier: string;
  outcomes: Array<[string, number]>;
}
const event = (eventId: string, ko: string, books: Book[]): Json => ({
  eventId,
  gameId: eventId,
  estimateStartTime: Date.parse(ko),
  markets: books.map((b, i) => ({
    id: `m${i + 1}`,
    name: b.name,
    desc: b.name,
    specifier: b.specifier,
    outcomes: b.outcomes.map(([desc, odds], j) => ({ id: `o${j + 1}`, desc, odds: String(odds) })),
  })),
});
const torinoBook = (yes: number, no: number, ko = "2026-10-12T18:45:00Z") =>
  event("sr:match:71945304", ko, [
    {
      name: "Home Team Or Over X.5",
      specifier: "total=2.5",
      outcomes: [
        ["Yes", yes],
        ["No", no],
      ],
    },
  ]);
const levanteBook = (over: number, under: number) =>
  event("sr:match:72478614", "2026-10-12T19:00:00Z", [
    {
      name: "Over/Under",
      specifier: "total=1.5",
      outcomes: [
        ["Over 1.5", over],
        ["Under 1.5", under],
      ],
    },
  ]);

function repriceDeps(live: Record<string, Json | null>, fetched: string[] = []): RepriceDeps {
  return {
    fetchEventData: async (id) => {
      fetched.push(id);
      const d = live[id];
      return d ? { data: d, reason: null } : { data: null, reason: "http_500" };
    },
    resolveLive: (data, target) => {
      const res = resolveSelection(data as never, target as never);
      return res.matched
        ? { matched: true, liveOdds: res.selection.odds, suspended: false }
        : { matched: false, liveOdds: null, suspended: res.unmatched?.reason === "suspended" };
    },
    mapMarket: (m, s) => mapMarket(m, s),
    evFloorFor: () => 0.02,
    pushAwareEv: (p, pi, odds) => (pi == null ? p * odds - 1 : (p - pi) * odds + pi - 1),
    pushProbOf: () => null,
    isPushCapableMarketType: () => false,
    directive: PARAMS,
    now: () => NOW,
  };
}
const boardIndex = directiveBoardIndex(REAL_METHOD);
const rowsOf = (over: Partial<Json>[] = [{}, {}]) =>
  BOARD_ROWS.map((r, i) => {
    const row = { ...r, ...(over[i] ?? {}) } as Json & {
      market: string;
      home: string;
      away: string;
    };
    return boardRepriceRow(row, boardIndex.get(`${row.eventId}|${row.market}`), PARAMS.slipRules);
  });

/* ═══ F1 — board re-price ════════════════════════════════════════════════════════ */

describe("[F1] board re-price of directive rows: vote-edge gate, not the EV floor", () => {
  it("joins every real board row to its method candidate, including 'Over 1.5' (type_key 'Over/Under Over 1.5')", () => {
    const rows = rowsOf();
    expect(rows.map((r) => r.bookAs?.market_name)).toEqual(["Home Team Or Over X.5", "Over/Under"]);
    // p_vote is carried through from the method file (the board row has none)
    expect(rows.map((r) => r.pVote)).toEqual([0.6712890544159884, 0.8424887910670901]);
    expect(rows.map((r) => r.staked)).toEqual([false, true]);
  });

  it("keeps an unstaked row at an UNCHANGED price although its p_val EV (-4.4%) is under the floor", async () => {
    // before the fix: live EV = 0.621 x 1.54 - 1 = -4.4% < 2% floor -> dropped at no price change
    const { rows, census } = await repriceBoardRows(
      rowsOf().slice(0, 1),
      repriceDeps({ "sr:match:71945304": torinoBook(1.54, 2.45) })
    );
    expect(census.dropped).toEqual([]);
    expect(rows).toHaveLength(1);
    expect(rows[0]?.liveOdds).toBe(1.54);
  });

  it("drops LIVE_VALUE_GONE when p_vote - fair_live < gates.edge_min (price within the 4% drift)", async () => {
    // Yes 1.50 / No 3.5 -> fair_live(Yes) ~0.70 > p_vote 0.671
    const { rows, census } = await repriceBoardRows(
      rowsOf().slice(0, 1),
      repriceDeps({ "sr:match:71945304": torinoBook(1.5, 3.5) })
    );
    expect(rows).toEqual([]);
    expect(census.dropped[0]?.reason).toMatch(
      /^LIVE_VALUE_GONE: g_live -0\.0\d+ < slip gate 0\.03/
    );
    expect(census.dropped[0]?.gLive).toBeLessThan(0.03);
  });

  it("drops a row whose live price drifted under 0.96 x stale, and one under the odds floor", async () => {
    const drift = await repriceBoardRows(
      rowsOf().slice(0, 1),
      repriceDeps({ "sr:match:71945304": torinoBook(1.45, 2.9) })
    );
    expect(drift.census.dropped[0]?.reason).toMatch(/^ODDS_DRIFT: live 1.45 < 0.96 x stale 1.54/);
    const floor = await repriceBoardRows(
      rowsOf([{ bookOdds: 1.26 }]).slice(0, 1),
      repriceDeps({ "sr:match:71945304": torinoBook(1.24, 4.5) })
    );
    expect(floor.census.dropped[0]?.reason).toMatch(/^ODDS_BELOW_MIN: live 1.24 < odds_min 1.25/);
  });

  it("drops a row kicking off in under 10 minutes without fetching it", async () => {
    const fetched: string[] = [];
    const { census } = await repriceBoardRows(
      rowsOf([{ kickoffUtc: "2026-10-12T09:30:00Z" }]).slice(0, 1),
      repriceDeps({ "sr:match:71945304": torinoBook(1.54, 2.45) }, fetched)
    );
    expect(fetched).toEqual([]);
    expect(census.dropped[0]?.reason).toMatch(/kickoff in 5\.0 min/);
  });

  it("a STAKED row keeps the EV test (§19.3); the same row unstaked is kept", async () => {
    const live = { "sr:match:72478614": levanteBook(1.35, 3.2) };
    const staked = await repriceBoardRows(rowsOf().slice(1), repriceDeps(live));
    expect(staked.census.dropped[0]?.reason).toMatch(/below the value floor/);
    const unstaked = await repriceBoardRows(
      rowsOf([{}, { stakePct: 0 }]).slice(1),
      repriceDeps(live)
    );
    expect(unstaked.census.dropped).toEqual([]);
    expect(unstaked.rows).toHaveLength(1);
  });
});

/* ═══ F2 — corner candidates ═════════════════════════════════════════════════════ */

describe("[F2] CORNERS legs resolve from record.corners.candidates", () => {
  it("both indexes carry the real corner candidate (pick null, nothing in `candidates`)", () => {
    const key = "sr:match:67126802|Away Team Total Corners Over 2.5";
    expect(methodLegIndex(REAL_METHOD).get(key)).toMatchObject({
      fixture: "Malmo v Kalmar FF",
      odds: 1.28,
      pVote: 0.8524725929980428,
      capType: "Away Team Total Corners|total=2.5",
      marketId: "cor_a_o25",
    });
    expect(directiveBindIndex(REAL_METHOD).get(key)?.bookAs).toEqual({
      market_name: "Away Team Total Corners",
      specifier: "total=2.5",
      selection_desc: "Over 2.5",
      odds: 1.28,
    });
  });
});

/* ═══ booking harness (real bindPick) ════════════════════════════════════════════ */

function bookingDeps(
  live: Record<string, Json>,
  opts: { boundOdds?: Record<string, number>; fetchLog?: string[] } = {}
): DirectiveBookingDeps {
  const fetchEventData = (async (eventId: string) => {
    opts.fetchLog?.push(eventId);
    const d = live[eventId];
    return d ? { data: d, reason: null } : { data: null, reason: "http_500" };
  }) as unknown as typeof realFetch;
  const bookAccumulator = (async (
    picks: Json[],
    o?: { fetchEventData?: (id: string) => Promise<{ data: unknown }> }
  ) => {
    const bookedLegs: Json[] = [];
    const unmatched: Json[] = [];
    for (const pick of picks) {
      const data = o?.fetchEventData
        ? (await o.fetchEventData(pick.eventId)).data
        : live[pick.eventId];
      const res = data ? bindPick(data as never, pick as never) : null;
      if (!res?.ok) {
        unmatched.push({ ...pick, unmatchedReason: res?.reason ?? "no_event" });
        continue;
      }
      const bo = opts.boundOdds?.[pick.eventId];
      bookedLegs.push(bo === undefined ? res.leg : { ...res.leg, boundOdds: bo });
    }
    return bookedLegs.length
      ? { code: "CODE1", loadUrl: "u", totalOdds: 2, bookedLegs, unmatched, bookedAt: "" }
      : {
          code: null,
          loadUrl: null,
          totalOdds: 0,
          bookedLegs,
          unmatched,
          bookedAt: "",
          error: "x",
        };
  }) as unknown as DirectiveBookingDeps["bookAccumulator"];
  return {
    bookAccumulator,
    fetchEventData,
    mapMarket,
    resolveSelection,
    isBannedEventId: () => false,
    now: () => NOW,
    log: () => {},
  };
}
const malmoBook = (over: number, under = 3.75) =>
  event("sr:match:67126802", "2026-10-12T17:00:00Z", [
    {
      name: "Away Team Total Corners",
      specifier: "total=2.5",
      outcomes: [
        ["Over 2.5", over],
        ["Under 2.5", under],
      ],
    },
  ]);

describe("[F2] the real CORNERS slip books end to end", () => {
  it("books the Malmo v Kalmar away-corners leg (it was 'no book_as outcome' before)", async () => {
    const out = await bookDirectiveSlips({
      method: REAL_METHOD,
      verify: null,
      params: PARAMS,
      deps: bookingDeps({ "sr:match:67126802": malmoBook(1.28) }),
    });
    const t = out.tickets.find((x) => x.kind === "CORNERS");
    expect(t?.code).toBe("CODE1");
    expect(t?.legCount).toBe(1);
    expect(t?.droppedLegs).toEqual([]);
  });
});

/* ═══ F3 — verifier slip-leg DROP ════════════════════════════════════════════════ */

describe("[F3] verifier slip_legs DROP verdicts remove the leg from THAT slip", () => {
  // The real verify_2026-10-12.json shape (checks.py `slip_legs`), with one DROP.
  const verify = {
    picks: [
      { eventId: "sr:match:72478614", market: "Over/Under Over 1.5", verdict: "PASS", reasons: [] },
    ],
    slip_legs: [
      {
        slip: "CORNERS",
        eventId: "sr:match:67126802",
        type_key: "Away Team Total Corners Over 2.5",
        verdict: "DROP",
        reasons: ["LEG: corner Over price 1.28 != sidecar 1.30"],
      },
      {
        slip: "ELITE",
        eventId: "sr:match:67126802",
        type_key: "Away Team Total Corners Over 2.5",
        verdict: "PASS",
        reasons: [],
      },
    ],
  };

  it("indexes DROP verdicts by slip|eventId|type_key (PASS ignored)", () => {
    const m = verifierSlipLegDropMap(verify);
    expect([...m.keys()]).toEqual(["CORNERS|sr:match:67126802|Away Team Total Corners Over 2.5"]);
    expect(m.values().next().value).toMatch(/^verifier DROP \(slip leg\): LEG: corner Over/);
  });

  it("the dropped leg is not booked; the slip omission names the verifier DROP", async () => {
    const out = await bookDirectiveSlips({
      method: REAL_METHOD,
      verify,
      params: PARAMS,
      deps: bookingDeps({ "sr:match:67126802": malmoBook(1.28) }),
    });
    const t = out.tickets.find((x) => x.kind === "CORNERS");
    expect(t).toBeUndefined(); // its only leg was dropped: no ticket, an omission
    expect(out.omissions.find((o) => o.startsWith("CORNERS"))).toMatch(
      /^CORNERS: all 1 method legs were dropped \(verifier DROP \(slip leg\)/
    );
  });
});

/* ═══ F4 — price check after the bind ════════════════════════════════════════════ */

describe("[F4] the booked price is checked against the floor and the drift rule", () => {
  it("drops a leg whose BOUND odds fell under 0.96 x stale after a clean re-price", async () => {
    const out = await bookDirectiveSlips({
      method: REAL_METHOD,
      verify: null,
      params: PARAMS,
      // re-price sees 1.28 (fine); the booker binds 1.20 (< 0.96 x 1.28 and < 1.25)
      deps: bookingDeps(
        { "sr:match:67126802": malmoBook(1.28) },
        { boundOdds: { "sr:match:67126802": 1.2 } }
      ),
    });
    const t = out.tickets.find((x) => x.kind === "CORNERS");
    expect(t?.code).toBeNull();
    expect(t?.safetyDrops?.[0]).toMatchObject({
      eventId: "sr:match:67126802",
      stage: "booked",
      reason: "ODDS_BELOW_MIN",
      liveOdds: 1.2,
    });
    expect(t?.safetyDrops?.[0]?.detail).toMatch(/^booked price: live 1.2 < odds_min 1.25/);
  });
});

/* ═══ F5 — shared cache + budget ═════════════════════════════════════════════════ */

describe("[F5] one live cache for the board and every slip, with a fetch-time budget", () => {
  it("a failed event costs ONE fetch per phase, never one per slip", async () => {
    // [2026-11-11] The failure memo now expires (90 s TTL) and, more importantly,
    // `bookDirectiveSlips` CLEARS remembered failures at the re-price → booking
    // boundary: a 4.5-min DNS outage during the re-price used to be served from
    // memory to every slip made of those events, and 13 slips booked nothing
    // although the wire was back by booking time. So the event is fetched once by
    // the re-price and once by booking — and then NEVER again per slip: the two
    // slips below share the second attempt.
    const calls: string[] = [];
    const cache = createLiveFetchCache(async (id) => {
      calls.push(id);
      return { data: null, reason: "http_503" };
    });
    await repriceBoardRows(rowsOf().slice(0, 1), {
      ...repriceDeps({}),
      fetchEventData: cache.fetch,
    });
    const afterReprice = calls.filter((id) => id === "sr:match:71945304").length;
    const deps = bookingDeps({});
    await bookDirectiveSlips({
      method: {
        ...REAL_METHOD,
        slips: {
          ...REAL_METHOD.slips,
          ELITE: [{ eventId: "sr:match:71945304", type_key: "Home Team Or Over Home or Over 2.5" }],
          EVENING: [
            { eventId: "sr:match:71945304", type_key: "Home Team Or Over Home or Over 2.5" },
          ],
        },
      },
      verify: null,
      params: PARAMS,
      // [2026-11-11] The bounded outage retry is pinned in
      // `bookingOutageRetry.test.ts`; here it is switched off so this test measures
      // exactly one thing — how many FETCHES a failed event costs per phase.
      deps: { ...deps, liveCache: cache, outageWaitMs: 0 },
    });
    const total = calls.filter((id) => id === "sr:match:71945304").length;
    expect(afterReprice).toBe(1);
    // one fresh attempt for the whole booking call (two slips read the same event),
    // not two: the phase boundary clears the memory once, the slips share what
    // follows.
    expect(total).toBe(2);
  });

  it("successes are reused for 2 minutes, then refetched", async () => {
    let t = 0;
    const calls: string[] = [];
    const cache = createLiveFetchCache(
      async (id) => {
        calls.push(id);
        return { data: { id }, reason: null };
      },
      { clock: () => t }
    );
    await cache.fetch("a");
    t = 119_000;
    await cache.fetch("a");
    t = 121_000;
    await cache.fetch("a");
    expect(calls).toEqual(["a", "a"]);
  });

  it("past the budget no fetch starts: the leg goes to the LIVE_UNVERIFIED policy", async () => {
    let t = 0;
    const calls: string[] = [];
    const cache = createLiveFetchCache(
      async (id) => {
        calls.push(id);
        t += 61_000; // a 4 x 15 s failing fetch
        return { data: null, reason: "TypeError:ENOTFOUND" };
      },
      { clock: () => t, budgetMs: 60_000 }
    );
    expect((await cache.fetch("a")).reason).toBe("TypeError:ENOTFOUND");
    expect(await cache.fetch("b")).toEqual({ data: null, reason: REPRICE_BUDGET_EXHAUSTED });
    expect(calls).toEqual(["a"]);
    // the safety loop then applies the stale-margin policy to "b"
    const leg: SafetyLeg & { eventId: string } = {
      fixture: "B v C",
      eventId: "b",
      market: "Over/Under | total=2.5 | Over 2.5",
      odds: 1.8,
      kickoffUtc: "2026-10-12T18:00:00Z",
      bookAs: { market_name: "Over/Under", specifier: "total=2.5", selection_desc: "Over 2.5" },
      pVote: 0.7,
      marketFair: 0.55,
      gateMin: 0.03,
    };
    const res = await bookSlipWithSafety(
      [leg],
      {
        fetchEventData: cache.fetch,
        resolveLive: () => ({ matched: false, liveOdds: null, suspended: false }),
        mapMarket: () => null,
        book: async (ls): Promise<SafetyBookOutcome<null>> => ({
          code: "C",
          bookedLegs: ls.map((l) => ({
            pick: { home: "B", away: "C", market: l.market, eventId: l.eventId ?? "" },
            selectionLabel: "Over 2.5",
            sportyMarket: "Over/Under",
            boundMarket: "Over/Under",
            boundSpecifier: "total=2.5",
            boundOutcome: "Over 2.5",
          })),
          unmatched: [],
          raw: null,
        }),
        rebuild: () => [],
        now: () => NOW,
        log: () => {},
      },
      PARAMS
    );
    expect(res.unverified[0]).toMatchObject({ eventId: "b", reason: REPRICE_BUDGET_EXHAUSTED });
    expect(calls).toEqual(["a"]);
  });

  it("ORACLE_REPRICE_BUDGET_MS: positive number, else 600000", () => {
    expect(resolveRepriceBudgetMs("90000")).toBe(90_000);
    expect(resolveRepriceBudgetMs("")).toBe(600_000);
    expect(resolveRepriceBudgetMs("-1")).toBe(600_000);
    expect(resolveRepriceBudgetMs("abc")).toBe(600_000);
  });
});

/* ═══ F6 — slip windows live ═════════════════════════════════════════════════════ */

describe("[F6] slip-specific odds windows re-applied at the live price", () => {
  const k = PARAMS.slipRules as NonNullable<BookingSafetyParams["slipRules"]>;
  it("the constants come from contract/method_params.json", () => {
    expect(k.longshotsOddsMin).toBe(1.6);
    expect(k.goalsFavOddsMaxExclusive).toBe(1.2);
    expect(k.dc12OddsMinExclusive).toBe(1.01);
  });

  const leg = (kind: Parameters<typeof legBookingRules>[0], odds: number) => ({
    fixture: "A v B",
    eventId: "e1",
    market: "m",
    odds,
    kickoffUtc: "2026-10-12T18:00:00Z",
    ...legBookingRules(kind, { marketType: "x" }, k),
  });
  // only the re-price stage matters here (the fake booker binds nothing)
  const run = async (l: SafetyLeg, live: number) => {
    const res = await bookSlipWithSafety(
      [l],
      {
        fetchEventData: async () => ({ data: { markets: [] }, reason: null }),
        resolveLive: () => ({ matched: true, liveOdds: live, suspended: false }),
        mapMarket: () => ({ sportyMarket: "m", sportySelection: "s" }),
        book: async () => ({ code: "C", bookedLegs: [], unmatched: [], raw: null }),
        rebuild: () => [],
        now: () => NOW,
        log: () => {},
      },
      PARAMS
    );
    return { drops: res.drops.filter((d) => d.stage === "reprice") };
  };

  it("LONGSHOTS: live 1.59 is dropped (needs >= 1.60), 1.60 stays", async () => {
    expect((await run(leg("LONGSHOTS", 1.62), 1.59)).drops[0]?.reason).toBe("ODDS_BELOW_MIN");
    expect((await run(leg("LONGSHOTS", 1.62), 1.6)).drops).toEqual([]);
  });

  it("GOALS_FAV: live 1.20 is dropped (must be < 1.20), 1.19 stays", async () => {
    const d = (await run(leg("GOALS_FAV", 1.18), 1.2)).drops[0];
    expect(d?.reason).toBe("ODDS_ABOVE_MAX");
    expect((await run(leg("GOALS_FAV", 1.18), 1.19)).drops).toEqual([]);
  });

  it("DC12: live exactly 1.01 is dropped (must be > 1.01), 1.02 stays", async () => {
    const d = (await run(leg("DC12", 1.05), 1.01)).drops[0];
    expect(d?.reason).toBe("ODDS_BELOW_MIN");
    expect(d?.detail).toBe("live 1.01 <= odds_min 1.01");
    expect((await run(leg("DC12", 1.05), 1.02)).drops).toEqual([]);
  });

  // [§18.2 odds ceiling live] LONGSHOTS and DC12 also close at gates.odds_max (3.20).
  const ODDS_MAX = (
    JSON.parse(readFileSync(resolve(ELEVEN_ROOT, "contract", "method_params.json"), "utf8")) as {
      gates: { odds_max: number };
    }
  ).gates.odds_max;

  it("the odds ceiling is gates.odds_max from contract/method_params.json", () => {
    expect(k.oddsMax).toBe(ODDS_MAX);
    expect(legBookingRules("LONGSHOTS", { marketType: "x" }, k).oddsCeil).toBe(ODDS_MAX);
    expect(legBookingRules("DC12", { marketType: "dc_12" }, k).oddsCeil).toBe(ODDS_MAX);
    // other slips keep their windows (no new ceiling)
    expect(legBookingRules("EVENING", { marketType: "x" }, k).oddsCeil).toBeUndefined();
    expect(legBookingRules("AH", { marketType: "x" }, k).oddsCeil).toBeUndefined();
  });

  it("LONGSHOTS: live above odds_max is dropped (ODDS_ABOVE_MAX), exactly odds_max stays", async () => {
    const d = (await run(leg("LONGSHOTS", 3.1), ODDS_MAX + 0.01)).drops[0];
    expect(d?.reason).toBe("ODDS_ABOVE_MAX");
    expect(d?.detail).toBe(`live ${ODDS_MAX + 0.01} > odds_max ${ODDS_MAX}`);
    expect((await run(leg("LONGSHOTS", 3.1), ODDS_MAX)).drops).toEqual([]);
  });

  it("DC12: live above odds_max is dropped (ODDS_ABOVE_MAX), exactly odds_max stays", async () => {
    expect((await run(leg("DC12", 3.0), 3.5)).drops[0]?.reason).toBe("ODDS_ABOVE_MAX");
    expect((await run(leg("DC12", 3.0), ODDS_MAX)).drops).toEqual([]);
  });

  it("other slips are not capped at odds_max live (EVENING at 3.50 stays)", async () => {
    expect((await run(leg("EVENING", 3.4), 3.5)).drops).toEqual([]);
  });
});

/* ═══ F8 — cap key ═══════════════════════════════════════════════════════════════ */

describe("[F8] the safety loop caps on cap_type and records every trimmed leg", () => {
  const mk = (i: number, capType: string, marketType: string): SafetyLeg & { eventId: string } => ({
    fixture: `H${i} v A${i}`,
    eventId: `sr:match:${i}`,
    market: `m${i}`,
    marketType,
    capType,
    odds: 1.9,
    kickoffUtc: "2026-10-12T18:00:00Z",
  });
  const deps = {
    fetchEventData: async () => ({ data: { markets: [] }, reason: null }),
    resolveLive: () => ({ matched: true, liveOdds: 1.9, suspended: false }),
    mapMarket: () => ({ sportyMarket: "m", sportySelection: "s" }),
    book: async (ls: readonly SafetyLeg[]): Promise<SafetyBookOutcome<null>> => ({
      code: "C",
      bookedLegs: [],
      unmatched: ls.map((l) => ({
        home: "",
        away: "",
        market: l.market,
        eventId: l.eventId ?? "",
      })),
      raw: null,
    }),
    rebuild: () => [],
    now: () => NOW,
    log: () => {},
  };

  it("two cap_types sharing the 'ah' market key are counted separately (engine key), no trim", async () => {
    const params = { ...PARAMS, maxSameMarketPerSlip: 1 };
    const legs = [
      mk(1, "Asian Handicap|", "ah_home_minus05"),
      mk(2, "2nd Half Asian Handicap|", "ah_sh_home_minus05"),
    ];
    const res = await bookSlipWithSafety(legs, deps, params);
    expect(res.drops.filter((d) => d.reason === "SLIP_CAP")).toEqual([]);
  });

  it("a leg over its cap_type allowance is recorded as SLIP_CAP (stage cap), not trimmed silently", async () => {
    const params = { ...PARAMS, maxSameMarketPerSlip: 1 };
    const legs = [mk(1, "Double Chance|", "dc_1x"), mk(2, "Double Chance|", "dc_x2")];
    const res = await bookSlipWithSafety(legs, deps, params);
    const cap = res.drops.filter((d) => d.reason === "SLIP_CAP");
    expect(cap).toHaveLength(1);
    expect(cap[0]).toMatchObject({ eventId: "sr:match:2", stage: "cap" });
    expect(cap[0]?.detail).toBe("cap_type Double Chance| already holds 1 legs");
  });
});
