import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { bookAccumulator, isTransportFailure, transportCauseOf } from "../src/index.js";

/** Minimal ActionablePick for one 1X2 Home leg. */
function pick() {
  return {
    home: "Roma",
    away: "Inter",
    league: "Serie A",
    kickoff: "2099-01-01T00:00:00Z",
    market: "1x2",
    side: "Home",
    odds: 1.9,
    stakePct: 1,
    confidence: 1,
    eventId: "sr:match:71945280",
  };
}

/** Live-shaped event payload: the engine's own 1X2 Home target binds the
 *  "1X2"/"1" outcome (mirrors resolveSelection's passing fixture). */
const EVENT_DATA = {
  eventId: "sr:match:71945280",
  gameId: "44617",
  estimateStartTime: Date.parse("2099-01-01T00:00:00Z"),
  markets: [
    {
      id: "1x2",
      name: "1X2",
      specifier: "",
      outcomes: [
        { id: "h", desc: "Home", odds: "1.90" },
        { id: "d", desc: "Draw", odds: "3.40" },
        { id: "a", desc: "Away", odds: "4.20" },
      ],
    },
  ],
};

const jsonRes = (status: number, body: unknown) => ({
  ok: status >= 200 && status < 300,
  status,
  json: async () => body,
});

describe("bookAccumulator — event-fetch resilience [2026-09-19]", () => {
  let errSpy: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    errSpy = vi.spyOn(process.stderr, "write").mockImplementation(() => true);
  });

  afterEach(() => {
    errSpy.mockRestore();
    vi.unstubAllGlobals();
  });

  it("retries ONE transport failure and still books the slip (no code lost to a blip)", async () => {
    // The 12:00 incident: a seconds-long resolver/network blip turned every
    // leg's fetch into a bare failure, and the whole booking code was lost.
    const dnsError = Object.assign(new TypeError("fetch failed"), {
      cause: { code: "ENOTFOUND" },
    });
    let eventCalls = 0;
    const fetchMock = vi.fn(async (url: string) => {
      if (String(url).includes("factsCenter/event")) {
        eventCalls += 1;
        if (eventCalls === 1) throw dnsError;
        return jsonRes(200, { bizCode: 10000, data: EVENT_DATA });
      }
      if (String(url).includes("orders/share")) {
        return jsonRes(200, {
          bizCode: 10000,
          data: { shareCode: "BLIP01", shareURL: "https://x/BLIP01" },
        });
      }
      throw new Error(`unexpected url ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);

    const res = await bookAccumulator([pick()]);

    expect(eventCalls).toBe(2); // one retry, exactly
    expect(res.code).toBe("BLIP01");
    expect(res.bookedLegs).toHaveLength(1);
    expect(res.unmatched).toHaveLength(0);
    expect(res.error).toBeUndefined();
  });

  it("does NOT retry a deterministic 4xx and reports the TRUE reason", async () => {
    let eventCalls = 0;
    const fetchMock = vi.fn(async (url: string) => {
      if (String(url).includes("factsCenter/event")) {
        eventCalls += 1;
        return jsonRes(403, {});
      }
      throw new Error(`unexpected url ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);

    const res = await bookAccumulator([pick()]);

    expect(eventCalls).toBe(1); // retrying a 403 cannot help
    expect(res.code).toBeNull();
    const logged = errSpy.mock.calls.map((c) => String(c[0])).join("");
    // The root-cause string the old swallow-and-return-null version hid:
    expect(logged).toContain("[http_403]");
  });

  it("[2026-10-12 review F5] uses the caller's fetcher (shared live cache): no event HTTP of its own", async () => {
    let eventCalls = 0;
    const fetchMock = vi.fn(async (url: string) => {
      if (String(url).includes("factsCenter/event")) {
        eventCalls += 1;
        return jsonRes(200, { bizCode: 10000, data: EVENT_DATA });
      }
      if (String(url).includes("orders/share")) {
        return jsonRes(200, { bizCode: 10000, data: { shareCode: "CACHE1" } });
      }
      throw new Error(`unexpected url ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);
    const asked: string[] = [];
    const cached = async (id: string) => {
      asked.push(id);
      return id === "sr:match:71945280"
        ? { data: EVENT_DATA as never, reason: null }
        : { data: null, reason: "http_503" };
    };

    const ok = await bookAccumulator([pick()], { fetchEventData: cached });
    expect(ok.code).toBe("CACHE1");
    const failed = await bookAccumulator([{ ...pick(), eventId: "sr:match:1" }], {
      fetchEventData: cached,
    });
    expect(failed.unmatched[0]?.unmatchedReason).toBe("fetch_failed:http_503");
    expect(asked).toEqual(["sr:match:71945280", "sr:match:1"]);
    expect(eventCalls).toBe(0); // the cached failure is not re-fetched / re-backed-off
  });

  it("reports a SportyBet business-code rejection verbatim", async () => {
    const fetchMock = vi.fn(async (url: string) => {
      if (String(url).includes("factsCenter/event")) {
        return jsonRes(200, { bizCode: 19001, data: EVENT_DATA });
      }
      throw new Error(`unexpected url ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);

    const res = await bookAccumulator([pick()]);

    expect(res.code).toBeNull();
    const logged = errSpy.mock.calls.map((c) => String(c[0])).join("");
    expect(logged).toContain("[bizCode_19001]");
  });

  it("[2026-10-03] kickoff buffer is 10 min: 20 min out books, 5 min out is skipped", async () => {
    const mk = (mins: number) =>
      vi.fn(async (url: string) => {
        if (String(url).includes("factsCenter/event"))
          return jsonRes(200, {
            bizCode: 10000,
            data: { ...EVENT_DATA, estimateStartTime: Date.now() + mins * 60_000 },
          });
        return jsonRes(200, {
          bizCode: 10000,
          data: { shareCode: "K1", shareURL: "https://x/K1" },
        });
      });
    vi.stubGlobal("fetch", mk(20));
    expect((await bookAccumulator([pick()])).bookedLegs).toHaveLength(1);
    vi.stubGlobal("fetch", mk(5));
    expect((await bookAccumulator([pick()])).bookedLegs).toHaveLength(0);
  });

  it("[2026-10-03] drift is recorded on the result and a +EV leg books at the LIVE price", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (String(url).includes("factsCenter/event"))
          return jsonRes(200, { bizCode: 10000, data: EVENT_DATA }); // live 1X2 home = 1.90
        return jsonRes(200, {
          bizCode: 10000,
          data: { shareCode: "D1", shareURL: "https://x/D1" },
        });
      })
    );
    // analysed 2.4 -> live 1.90 (-21%); p=0.6 => EV +14%
    const res = await bookAccumulator([{ ...pick(), odds: 2.4, confidence: 0.6, modelProb: 0.6 }]);
    expect(res.code).toBe("D1");
    expect(res.priceDrift).toHaveLength(1);
    expect(res.priceDrift?.[0]).toMatchObject({ analysedOdds: 2.4, liveOdds: 1.9, booked: true });
    expect(res.priceDrift?.[0]?.evLive).toBeCloseTo(0.6 * 1.9 - 1, 9);
  });

  it("[2026-10-03 review F2] pick without modelProb keeps the 25% tolerance (confidence is ignored)", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (String(url).includes("factsCenter/event"))
          return jsonRes(200, { bizCode: 10000, data: EVENT_DATA }); // live 1.90
        return jsonRes(200, {
          bizCode: 10000,
          data: { shareCode: "D2", shareURL: "https://x/D2" },
        });
      })
    );
    // analysed 2.0 -> live 1.90 (-5%): confidence 0 must NOT drop the leg
    const res = await bookAccumulator([{ ...pick(), odds: 2.0, confidence: 0 }]);
    expect(res.code).toBe("D2");
    expect(res.bookedLegs[0]?.odds).toBe("1.9");
  });

  it("[2026-11-11] an outage is reported as the wire, not as a failed mapping", async () => {
    // The 2026-11-11 defect: every event read failed with ENOTFOUND and each of the
    // 13 board slips came back as "no picks could be mapped to SportyBet selections"
    // — a mapping bug the owner could only chase, although the slip had never been
    // compared to the live book. The result now names the outage AND flags itself.
    const cached = async () => ({ data: null, reason: "TypeError:ENOTFOUND" });
    const res = await bookAccumulator([pick()], { fetchEventData: cached });
    expect(res.code).toBeNull();
    expect(res.networkDown).toBe(true);
    expect(res.error).toBe("booking unavailable - SportyBet unreachable (TypeError:ENOTFOUND)");
  });

  it("[2026-11-11] a mixed failure set is NOT an outage: one market-level reason wins", async () => {
    const cached = async (id: string) =>
      id === "sr:match:71945280"
        ? { data: null, reason: "TypeError:ENOTFOUND" }
        : { data: null, reason: "bizCode_5001" };
    const res = await bookAccumulator([pick(), { ...pick(), eventId: "sr:match:2" }], {
      fetchEventData: cached,
    });
    expect(res.code).toBeNull();
    expect(res.networkDown).toBeUndefined();
    expect(res.error).toBe("no picks could be mapped to SportyBet selections");
  });
});

describe("[2026-11-11] the transport-reason list is pinned", () => {
  it("classifies wire failures and server verdicts", () => {
    const wire = [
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
      "network_down",
      "fetch_threw",
    ];
    const book = ["bizCode_5001", "no_data", "http_400", "http_404", "unmappable", ""];
    for (const r of wire) expect(isTransportFailure(r), r).toBe(true);
    for (const r of book) expect(isTransportFailure(r), r).toBe(false);
    // The runtime keeps a deliberate copy (`isTransportFetchReason`) because
    // importing this module there would pull Playwright into every consumer; the
    // two lists' parity is pinned in packages/runtime/test/liveCacheOutage.test.ts.
  });

  it("transportCauseOf returns a cause only when EVERY failed leg failed on the wire", () => {
    expect(
      transportCauseOf([
        { unmatchedReason: "fetch_failed:TypeError:ENOTFOUND" },
        { unmatchedReason: "fetch_failed:EAI_AGAIN" },
      ])
    ).toBe("TypeError:ENOTFOUND");
    expect(
      transportCauseOf([{ unmatchedReason: "fetch_failed:TypeError:ENOTFOUND" }, {}])
    ).toBeNull();
    expect(transportCauseOf([])).toBeNull();
  });
});
