/**
 * [2026-11-11] The booking step must not mistake a DNS outage for a market
 * verdict — and must retry a slip ONCE when the wire comes back.
 *
 * Reproduces the 2026-11-11 failure at the booking layer: every event fetch
 * returns `TypeError:ENOTFOUND`, so the safety loop drops the slip's only leg.
 * Before the fix the slip was reported as "no picks could be mapped to SportyBet
 * selections" (a mapping bug the owner could only chase), and any retry waited
 * for the next run — by which time 13 slips had lost their codes.
 *
 * Pinned here:
 *   - a slip whose every failure is the WIRE is retried once, out of one bounded
 *     budget, after the book answers again;
 *   - a slip that failed for a MARKET reason is never retried (a 404 does not
 *     heal);
 *   - `waitForLiveBook` gives up at the budget instead of hanging the report.
 */
import {
  bindPick,
  mapMarket,
  type fetchEventData as realFetch,
  resolveSelection,
} from "@oracle/booking";
import { describe, expect, it } from "vitest";
import { type BookingSafetyParams, loadBookingSafetyParams } from "../src/reprice.js";
import {
  bookDirectiveSlips,
  type DirectiveBookingDeps,
  type MethodFileLike,
  outageCauseOf,
  waitForLiveBook,
} from "../src/top39Pipeline.js";
import { ELEVEN_ROOT } from "./fixtures/elevenRoot.js";

// biome-ignore lint/suspicious/noExplicitAny: loose fixture JSON
type Json = Record<string, any>;
const PARAMS: BookingSafetyParams = loadBookingSafetyParams(ELEVEN_ROOT);
const NOW = new Date("2026-10-12T09:25:00Z");
const EVENT = "sr:match:67126802";

/** The corners-only method record of `method_2026-10-12.json`, one slip. */
const METHOD: MethodFileLike & Json = {
  METHOD_VERSION: "2026-10-12.3",
  records: [
    {
      eventId: EVENT,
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
            p_raw: 0.8524725929980428,
            p_vote: 0.8524725929980428,
            p: 0.7693825790646682,
            g: 0.10073648188696904,
            ev: -0.015190298797224666,
            qualifies: true,
          },
        ],
      },
    },
  ],
  slips: {
    CORNERS: [
      {
        eventId: EVENT,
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

/** The live book the retry finally sees. */
const liveEvent = (odds = 1.28): Json => ({
  eventId: EVENT,
  gameId: EVENT,
  estimateStartTime: Date.parse("2026-10-12T17:00:00Z"),
  markets: [
    {
      id: "m1",
      name: "Away Team Total Corners",
      desc: "Away Team Total Corners",
      specifier: "total=2.5",
      outcomes: [
        { id: "o1", desc: "Over 2.5", odds: String(odds) },
        { id: "o2", desc: "Under 2.5", odds: "3.75" },
      ],
    },
  ],
});

function deps(opts: {
  /** Read at call time, so a test can "bring the wire back" mid-run. */
  up: () => boolean;
  reason: string;
  log?: string[];
}): DirectiveBookingDeps {
  const live = liveEvent();
  const fetchEventData = (async (eventId: string) => {
    if (!opts.up()) return { data: null, reason: opts.reason };
    return eventId === EVENT ? { data: live, reason: null } : { data: null, reason: "http_404" };
  }) as unknown as typeof realFetch;
  const bookAccumulator = (async (
    picks: Json[],
    o?: { fetchEventData?: (id: string) => Promise<{ data: unknown }> }
  ) => {
    const bookedLegs: Json[] = [];
    const unmatched: Json[] = [];
    for (const pick of picks) {
      const data = o?.fetchEventData ? (await o.fetchEventData(pick.eventId)).data : live;
      const res = data ? bindPick(data as never, pick as never) : null;
      if (!res?.ok) {
        // The real booker reports a fetch failure as `fetch_failed:<reason>` — the
        // booking step's outage detector reads exactly that shape.
        unmatched.push({
          ...pick,
          unmatchedReason: data ? (res?.reason ?? "no_event") : `fetch_failed:${opts.reason}`,
        });
        continue;
      }
      bookedLegs.push(res.leg);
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
          error: "none",
        };
  }) as unknown as DirectiveBookingDeps["bookAccumulator"];
  return {
    bookAccumulator,
    fetchEventData,
    mapMarket,
    resolveSelection,
    isBannedEventId: () => false,
    now: () => NOW,
    log: (line: string) => opts.log?.push(line),
  };
}

describe("[2026-11-11] a wire outage is retried once, a market verdict is not", () => {
  it("retries the slip when every leg failed with ENOTFOUND and the wire comes back", async () => {
    let up = false;
    let slept = 0;
    const log: string[] = [];
    const base = deps({ up: () => up, reason: "TypeError:ENOTFOUND", log });
    const out = await bookDirectiveSlips({
      method: METHOD,
      verify: null,
      params: PARAMS,
      deps: {
        ...base,
        // The outage wait: the first sleep is the wire coming back.
        sleep: async () => {
          slept += 1;
          up = true;
        },
        outageWaitMs: 60_000,
      },
    });
    const t = out.tickets.find((x) => x.kind === "CORNERS");
    expect(t?.code).toBe("CODE1");
    expect(slept).toBe(1);
    expect(log.join("\n")).toMatch(/OUTAGE-RETRY CORNERS: TypeError:ENOTFOUND/);
  });

  it("never waits or retries when the failure is the market's own answer", async () => {
    let slept = 0;
    const log: string[] = [];
    const out = await bookDirectiveSlips({
      method: METHOD,
      verify: null,
      params: PARAMS,
      deps: {
        ...deps({ up: () => true, reason: "bizCode_5001", log }),
        // up() === true but the fake still answers bizCode_5001 only when asked
        // for a failing reason — so drive the failure explicitly:
        fetchEventData: (async () => ({ data: null, reason: "bizCode_5001" })) as never,
        sleep: async () => {
          slept += 1;
        },
        outageWaitMs: 60_000,
      },
    });
    const t = out.tickets.find((x) => x.kind === "CORNERS");
    expect(t?.code).toBeNull();
    expect(slept).toBe(0); // a deterministic verdict is not an outage
    expect(log.join("\n")).not.toMatch(/OUTAGE-RETRY/);
  });

  it("gives up at the budget instead of hanging the report", async () => {
    const out = await bookDirectiveSlips({
      method: METHOD,
      verify: null,
      params: PARAMS,
      deps: {
        ...deps({ up: () => false, reason: "TypeError:ENOTFOUND" }),
        sleep: async () => {},
        outageWaitMs: 40_000, // two 20 s steps, then spent
      },
    });
    expect(out.tickets.find((x) => x.kind === "CORNERS")?.code).toBeNull();
    // The reason the owner reads must name the wire, not a mapping failure.
    const err = out.tickets.find((x) => x.kind === "CORNERS")?.error ?? "";
    expect(err).toMatch(/unreachable|ENOTFOUND|network/i);
  });
});

describe("[2026-11-11] outageCauseOf: the wire, or the book", () => {
  it("returns the shared transport cause only when EVERY failure was the wire", () => {
    expect(
      outageCauseOf([
        { unmatchedReason: "fetch_failed:TypeError:ENOTFOUND" },
        { unmatchedReason: "fetch_failed:UND_ERR_CONNECT_TIMEOUT" },
      ])
    ).toBe("TypeError:ENOTFOUND");
    expect(
      outageCauseOf([
        { unmatchedReason: "fetch_failed:TypeError:ENOTFOUND" },
        { unmatchedReason: "no_market" },
      ])
    ).toBeNull();
  });

  it("falls back to the safety drops' fetch_failed detail", () => {
    expect(
      outageCauseOf(
        [],
        [
          { detail: "live book unavailable (TypeError:ENOTFOUND); thin margin" },
          { detail: "live book unavailable (EAI_AGAIN); thin margin" },
        ]
      )
    ).toBe("TypeError:ENOTFOUND");
    expect(
      outageCauseOf([], [{ detail: "live book unavailable (fetch_failed:TypeError:ENOTFOUND)" }])
    ).toBe("TypeError:ENOTFOUND");
    expect(outageCauseOf([], [{ detail: "market missing" }])).toBeNull();
  });
});

describe("[2026-11-11] waitForLiveBook: bounded probing", () => {
  it("returns recovered as soon as a probe answers", async () => {
    let slept = 0;
    const r = await waitForLiveBook({
      probe: async () => true,
      budgetMs: 60_000,
      stepMs: 15_000,
      sleep: async (ms) => {
        slept += ms;
      },
    });
    expect(r).toEqual({ sleptMs: 15_000, recovered: true });
    expect(slept).toBe(15_000);
  });

  it("spends the whole budget and reports not-recovered", async () => {
    let slept = 0;
    const r = await waitForLiveBook({
      probe: async () => false,
      budgetMs: 40_000,
      stepMs: 15_000,
      sleep: async (ms) => {
        slept += ms;
      },
    });
    expect(r.recovered).toBe(false);
    expect(slept).toBe(40_000);
  });
});
