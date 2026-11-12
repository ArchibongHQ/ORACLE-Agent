/**
 * [2026-11-11] The live-book cache must survive a transient outage WITHOUT
 * losing the day.
 *
 * What went wrong: a ~4.5-minute DNS window (`TypeError:ENOTFOUND`) during the
 * board re-price was memoised FOREVER by `createLiveFetchCache`. Every slip that
 * draws from those 32 board events then got the memorised failure with zero
 * network calls and booked nothing, while the one slip built from non-board
 * events fetched fresh minutes later and booked 18 legs. One bad resolver window
 * cost 13 slips their codes.
 *
 * The contract pinned here:
 *   - a remembered FAILURE expires (90 s), so a recovered wire is felt by the
 *     next phase;
 *   - `clearFailures()` forgets everything at a phase boundary;
 *   - after `LIVE_OUTAGE_STRIKES` consecutive transport failures the breaker
 *     answers `network_down` immediately (no dead backoff per event) until the
 *     cooldown lapses, then one real probe decides;
 *   - a deterministic server verdict (`bizCode_*`, `no_data`) never opens the
 *     breaker, and the transport-reason list is IDENTICAL to the booker's.
 */
import { isTransportFailure } from "@oracle/booking";
import { describe, expect, it } from "vitest";
import {
  createLiveFetchCache,
  isTransportFetchReason,
  LIVE_CACHE_FAILURE_TTL_MS,
  LIVE_OUTAGE_COOLDOWN_MS,
  LIVE_OUTAGE_STRIKES,
  NETWORK_DOWN,
  resolveOutageWaitMs,
} from "../src/reprice.js";

const wireDown = { data: null, reason: "TypeError:ENOTFOUND" };

describe("[2026-11-11] live cache: failures expire instead of poisoning the run", () => {
  it("a remembered failure is served inside the TTL and re-attempted after it", async () => {
    let t = 0;
    const calls: string[] = [];
    const cache = createLiveFetchCache(
      async (id) => {
        calls.push(id);
        return wireDown;
      },
      { clock: () => t }
    );
    expect((await cache.fetch("a")).reason).toBe("TypeError:ENOTFOUND");
    t = LIVE_CACHE_FAILURE_TTL_MS - 1_000;
    expect((await cache.fetch("a")).reason).toBe("TypeError:ENOTFOUND");
    expect(calls).toEqual(["a"]); // still memoised: no second backoff ladder

    t = LIVE_CACHE_FAILURE_TTL_MS + 1;
    await cache.fetch("a");
    expect(calls).toEqual(["a", "a"]); // the wire is tried again
  });

  it("clearFailures() forgets every failure and closes the breaker", async () => {
    let t = 0;
    const calls: string[] = [];
    const cache = createLiveFetchCache(
      async (id) => {
        calls.push(id);
        return wireDown;
      },
      { clock: () => t }
    );
    await cache.fetch("a");
    cache.clearFailures();
    await cache.fetch("a");
    expect(calls).toEqual(["a", "a"]);
    expect(cache.isDown()).toBe(false);
  });

  it("a success clears the strike count, so scattered blips never open the breaker", async () => {
    let t = 0;
    const cache = createLiveFetchCache(
      async (id) => (id.startsWith("fail") ? wireDown : { data: { id }, reason: null }),
      { clock: () => t }
    );
    for (let i = 0; i < LIVE_OUTAGE_STRIKES + 1; i++) {
      await cache.fetch(`fail${i}`);
      await cache.fetch(`ok${i}`);
    }
    expect(cache.isDown()).toBe(false);
  });
});

describe("[2026-11-11] live cache: the outage breaker", () => {
  it("opens after N transport failures, answers network_down without fetching, then probes once", async () => {
    let t = 0;
    const calls: string[] = [];
    const cache = createLiveFetchCache(
      async (id) => {
        calls.push(id);
        return wireDown;
      },
      { clock: () => t }
    );
    for (let i = 0; i < LIVE_OUTAGE_STRIKES; i++) await cache.fetch(`e${i}`);
    expect(cache.isDown()).toBe(true);

    // While down: an immediate answer, and NO network call, so 32 board events
    // cannot each burn a backoff ladder.
    expect(await cache.fetch("e9")).toEqual({ data: null, reason: NETWORK_DOWN });
    expect(calls).toHaveLength(LIVE_OUTAGE_STRIKES);

    // Cooldown lapses ⇒ exactly one real attempt decides whether the wire is back.
    t += LIVE_OUTAGE_COOLDOWN_MS + 1;
    expect(cache.isDown()).toBe(false);
    await cache.fetch("e9");
    expect(calls).toHaveLength(LIVE_OUTAGE_STRIKES + 1);
  });

  it("a deterministic server verdict never opens the breaker", async () => {
    const cache = createLiveFetchCache(async () => ({ data: null, reason: "bizCode_5001" }));
    for (let i = 0; i < LIVE_OUTAGE_STRIKES + 2; i++) await cache.fetch(`e${i}`);
    expect(cache.isDown()).toBe(false);
  });

  it("a recovered probe closes the breaker for good", async () => {
    let t = 0;
    let up = false;
    const cache = createLiveFetchCache(
      async (id) => (up ? { data: { id }, reason: null } : wireDown),
      { clock: () => t }
    );
    for (let i = 0; i < LIVE_OUTAGE_STRIKES; i++) await cache.fetch(`e${i}`);
    expect(cache.isDown()).toBe(true);
    up = true;
    t += LIVE_OUTAGE_COOLDOWN_MS + 1;
    expect((await cache.fetch("probe")).data).toEqual({ id: "probe" });
    expect(cache.isDown()).toBe(false);
  });
});

describe("[2026-11-11] the transport-reason list is one list", () => {
  /** Reasons that mean "the wire", not "this event". */
  const WIRE = [
    "TypeError:ENOTFOUND",
    "EAI_AGAIN",
    "TypeError:fetch failed",
    "UND_ERR_CONNECT_TIMEOUT",
    "ECONNRESET",
    "ECONNREFUSED",
    "ETIMEDOUT",
    "socket hang up",
    "http_500",
    "http_503",
    "http_429",
    "http_408",
    "http_425",
    NETWORK_DOWN,
    "fetch_threw",
  ];
  /** Reasons that are the server's verdict on THIS event (or our own budget). */
  const BOOK = [
    "bizCode_5001",
    "no_data",
    "http_400",
    "http_404",
    "unmappable",
    "no_live_price",
    "reprice_budget_exhausted",
    "",
  ];

  it("reprice's matcher classifies the wire and the book correctly", () => {
    for (const r of WIRE) expect(isTransportFetchReason(r), r).toBe(true);
    for (const r of BOOK) expect(isTransportFetchReason(r), r).toBe(false);
  });

  it("the booker's matcher agrees on every reason (the two copies cannot drift)", () => {
    // `packages/runtime/src/reprice.ts` keeps its own copy so that importing the
    // runtime never pulls Playwright in via `@oracle/booking`'s index (which
    // re-exports the browser `loadCode`). Duplication is safe only while both
    // lists answer the same way — this is that check.
    for (const r of [...WIRE, ...BOOK]) {
      expect(isTransportFailure(r), r).toBe(isTransportFetchReason(r));
    }
  });
});

describe("[2026-11-11] the outage wait budget is bounded and configurable", () => {
  it("defaults to 5 minutes and honours a positive override", () => {
    expect(resolveOutageWaitMs("")).toBe(300_000);
    expect(resolveOutageWaitMs("120000")).toBe(120_000);
    expect(resolveOutageWaitMs("0")).toBe(300_000);
    expect(resolveOutageWaitMs("not-a-number")).toBe(300_000);
  });
});
