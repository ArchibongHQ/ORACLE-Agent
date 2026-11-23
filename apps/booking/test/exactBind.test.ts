/** [2026-10-11] Exact-bind path: a pick carrying the engine's `bookAs` triple is
 *  bound by exact equality on the live (market name|desc, specifier, outcome
 *  desc) — never through mapMarket — and every booked leg reports what the live
 *  book ACTUALLY bound. Runs the REAL bookAccumulator / fetchEventData /
 *  resolveSelection with HTTP mocked (no network). */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type BookAs, type BookablePick, bindPick, bookAccumulator } from "../src/index.js";
import type { SportyBetEventData } from "../src/resolveSelection.js";

const EVENT_ID = "sr:match:900001";
const KICKOFF = Date.parse("2099-01-01T18:00:00Z");

const mk = (
  id: string,
  name: string,
  specifier: string,
  outcomes: Array<[string, string, string]>,
  desc?: string
) => ({
  id,
  name,
  ...(desc ? { desc } : {}),
  specifier,
  outcomes: outcomes.map(([oid, d, odds]) => ({ id: oid, desc: d, odds })),
});

/** A live-shaped factsCenter event (shapes as captured in the sidecar's allMarkets). */
const LIVE: SportyBetEventData = {
  eventId: EVENT_ID,
  gameId: "55501",
  estimateStartTime: KICKOFF,
  markets: [
    mk("1", "1X2", "", [
      ["1", "Home", "2.10"],
      ["2", "Draw", "3.30"],
      ["3", "Away", "3.60"],
    ]),
    mk("16", "Handicap", "hcp=-0.5", [
      ["1714", "Home (-0.5)", "2.10"],
      ["1715", "Away (+0.5)", "1.75"],
    ]),
    mk("16", "Handicap", "hcp=0.5", [
      ["1714", "Home (+0.5)", "1.40"],
      ["1715", "Away (-0.5)", "2.90"],
    ]),
    mk("16", "Handicap", "hcp=-1", [
      ["1714", "Home (-1.0)", "4.90"],
      ["1715", "Away (+1.0)", "1.18"],
    ]),
    mk("16", "Handicap", "hcp=0", [
      ["1714", "Home (0)", "1.55"],
      ["1715", "Away (0)", "2.45"],
    ]),
    // [2026-11-23 issue 3] 3-way handicap, ids as captured live for sr:match:73206592
    // (Jeddah v Damac, 23 Nov sidecar allMarkets): same name "Handicap" as AH.
    mk(
      "14",
      "Handicap",
      "hcp=1:0",
      [
        ["1711", "Home (1:0)", "2.15"],
        ["1712", "Draw (1:0)", "3.60"],
        ["1713", "Away (1:0)", "2.60"],
      ],
      "Handicap 1:0"
    ),
    mk("62", "2nd Half - Double Chance", "", [
      ["9", "Home or Draw", "1.30"],
      ["10", "Home or Away", "1.45"],
      ["11", "Draw or Away", "1.60"],
    ]),
    mk("60", "2nd Half - 1X2", "", [
      ["1", "Home", "2.60"],
      ["2", "Draw", "2.30"],
      ["3", "Away", "3.90"],
    ]),
    mk("18", "Over/Under", "total=2.5", [
      ["12", "Over 2.5", "1.80"],
      ["13", "Under 2.5", "2.00"],
    ]),
    mk(
      "19",
      "Home O/U",
      "total=2.5",
      [
        ["12", "Over 2.5", "3.10"],
        ["13", "Under 2.5", "1.33"],
      ],
      "Roma Over/Under"
    ),
    mk(
      "19",
      "Home O/U",
      "total=1.5",
      [
        ["12", "Over 1.5", "1.70"],
        ["13", "Under 1.5", "2.05"],
      ],
      "Roma Over/Under"
    ),
    mk("450001", "Goal Bounds", "", [
      ["1", "0-2", "2.00"],
      ["2", "3-5+", "1.85"],
      ["3", "2-5+", "1.30"],
    ]),
    mk("450003", "Goal Bounds - Away", "", [
      ["1", "0", "3.40"],
      ["2", "1-3+", "1.33"],
    ]),
    mk(
      "858",
      "Away Team Or Over X.5",
      "total=2.5",
      [
        ["74", "Yes", "1.50"],
        ["76", "No", "2.40"],
      ],
      "Away or Over 2.5"
    ),
  ],
};

const pick = (over: Partial<BookablePick> = {}): BookablePick => ({
  home: "Roma",
  away: "Inter",
  league: "Serie A",
  kickoff: "2099-01-01T18:00:00Z",
  market: "Over 2.5 Goals",
  side: null,
  odds: 1.8,
  stakePct: 0,
  confidence: 0,
  tier: "qualified",
  eventId: EVENT_ID,
  ...over,
});

const ba = (market_name: string, specifier: string, selection_desc: string): BookAs => ({
  market_name,
  specifier,
  selection_desc,
});

describe("bindPick — exact bookAs bind (real resolver, no label mapping)", () => {
  const cases: Array<[string, BookAs, { marketId: string; spec: string; outcome: string }]> = [
    [
      "AH positive line Away (+0.5) -> hcp=-0.5",
      ba("Handicap", "hcp=-0.5", "Away (+0.5)"),
      { marketId: "16", spec: "hcp=-0.5", outcome: "1715" },
    ],
    [
      "AH negative line Away (-0.5) -> hcp=0.5",
      ba("Handicap", "hcp=0.5", "Away (-0.5)"),
      { marketId: "16", spec: "hcp=0.5", outcome: "1715" },
    ],
    [
      "AH whole line Home (-1.0)",
      ba("Handicap", "hcp=-1", "Home (-1.0)"),
      { marketId: "16", spec: "hcp=-1", outcome: "1714" },
    ],
    [
      "AH zero line Home (0)",
      ba("Handicap", "hcp=0", "Home (0)"),
      { marketId: "16", spec: "hcp=0", outcome: "1714" },
    ],
    [
      "3-way handicap Home (1:0) -> hcp=1:0 market 14, not an AH line",
      ba("Handicap", "hcp=1:0", "Home (1:0)"),
      { marketId: "14", spec: "hcp=1:0", outcome: "1711" },
    ],
    [
      "3-way handicap Draw (1:0)",
      ba("Handicap", "hcp=1:0", "Draw (1:0)"),
      { marketId: "14", spec: "hcp=1:0", outcome: "1712" },
    ],
    [
      "2nd Half - Double Chance Home or Away",
      ba("2nd Half - Double Chance", "", "Home or Away"),
      { marketId: "62", spec: "", outcome: "10" },
    ],
    [
      "2nd Half - 1X2 Draw",
      ba("2nd Half - 1X2", "", "Draw"),
      { marketId: "60", spec: "", outcome: "2" },
    ],
    [
      "Home O/U Over 2.5 (total=2.5), not the 1.5 rung",
      ba("Home O/U", "total=2.5", "Over 2.5"),
      { marketId: "19", spec: "total=2.5", outcome: "12" },
    ],
    [
      "match Goal Bounds 3-5+",
      ba("Goal Bounds", "", "3-5+"),
      { marketId: "450001", spec: "", outcome: "2" },
    ],
    [
      "team Goal Bounds - Away 1-3+",
      ba("Goal Bounds - Away", "", "1-3+"),
      { marketId: "450003", spec: "", outcome: "2" },
    ],
    [
      "market matched on its desc (Away or Over 2.5 / Yes)",
      ba("Away or Over 2.5", "total=2.5", "Yes"),
      { marketId: "858", spec: "total=2.5", outcome: "74" },
    ],
  ];

  for (const [name, bookAs, want] of cases) {
    it(name, () => {
      // A deliberately WRONG label proves the label is never consulted.
      const r = bindPick(LIVE, pick({ market: "1X2", side: "Away", bookAs }));
      expect(r.ok, r.ok ? "" : `${r.reason} ${r.message ?? ""}`).toBe(true);
      if (!r.ok) return;
      expect(r.selection).toMatchObject({
        marketId: want.marketId,
        specifier: want.spec,
        outcomeId: want.outcome,
      });
      const live = LIVE.markets?.find((m) => m.id === want.marketId && m.specifier === want.spec);
      const oc = live?.outcomes?.find((o) => o.id === want.outcome);
      expect(r.leg).toMatchObject({
        boundMarketId: want.marketId,
        boundMarket: live?.name,
        boundMarketDesc: live?.desc ?? null,
        boundSpecifier: want.spec,
        boundOutcomeId: want.outcome,
        boundOutcome: oc?.desc,
        boundOdds: Number(oc?.odds),
        sportyMarket: bookAs.market_name,
        sportySelection: bookAs.selection_desc,
      });
    });
  }

  it("normalises only whitespace, case and the unicode minus", () => {
    const r = bindPick(LIVE, pick({ bookAs: ba("  handicap ", "hcp=−0.5", "away  (+0.5)") }));
    expect(r.ok && r.selection.outcomeId).toBe("1715");
    // "Away 0.5" (a label: brackets and sign lost) is NOT the live outcome
    const bad = bindPick(LIVE, pick({ bookAs: ba("Handicap", "hcp=-0.5", "Away 0.5") }));
    expect(bad).toMatchObject({ ok: false, reason: "BOOK_AS_NOT_OFFERED" });
    // a different number spelling is a different specifier (exact, not numeric)
    const spec = bindPick(LIVE, pick({ bookAs: ba("Over/Under", "total=2.50", "Over 2.5") }));
    expect(spec).toMatchObject({ ok: false, reason: "BOOK_AS_NOT_OFFERED" });
  });

  it("bookAs not offered -> BOOK_AS_NOT_OFFERED; never falls back to the (bindable) label", () => {
    const p = pick({
      market: "Over 2.5 Goals", // the label path WOULD bind Over/Under total=2.5
      bookAs: ba("Over/Under", "total=3.5", "Over 3.5"),
    });
    expect(bindPick(LIVE, { ...p, bookAs: undefined }).ok).toBe(true); // label alone binds
    const r = bindPick(LIVE, p);
    expect(r).toMatchObject({ ok: false, reason: "BOOK_AS_NOT_OFFERED" });
  });

  it("a suspended exact outcome is `suspended`, not re-bound", () => {
    const data: SportyBetEventData = {
      ...LIVE,
      markets: [mk("18", "Over/Under", "total=2.5", [["12", "Over 2.5", "1.00"]])],
    };
    const r = bindPick(data, pick({ bookAs: ba("Over/Under", "total=2.5", "Over 2.5") }));
    expect(r).toMatchObject({ ok: false, reason: "suspended" });
  });

  it("legacy label path (no bookAs) is unchanged and also reports the bound market", () => {
    const r = bindPick(LIVE, pick({ market: "Over 2.5 Goals", side: null }));
    expect(r.ok).toBe(true);
    if (!r.ok) return;
    expect(r.leg).toMatchObject({
      sportyMarket: "Over/Under",
      sportySelection: "Over 2.5",
      line: 2.5,
      boundMarketId: "18",
      boundMarket: "Over/Under",
      boundSpecifier: "total=2.5",
      boundOutcomeId: "12",
      boundOutcome: "Over 2.5",
    });
  });
});

describe("bookAccumulator — exact bind end to end (HTTP mocked)", () => {
  let posted: unknown[] = [];
  let errSpy: ReturnType<typeof vi.spyOn>;
  const jsonRes = (body: unknown) => ({ ok: true, status: 200, json: async () => body });

  beforeEach(() => {
    posted = [];
    errSpy = vi.spyOn(process.stderr, "write").mockImplementation(() => true);
    vi.spyOn(process.stdout, "write").mockImplementation(() => true);
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        if (String(url).includes("/orders/share")) {
          posted.push(JSON.parse(String(init?.body)));
          return jsonRes({ bizCode: 10000, data: { shareCode: "EXACT1" } });
        }
        return jsonRes({ bizCode: 10000, data: LIVE });
      })
    );
  });
  afterEach(() => {
    errSpy.mockRestore();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("posts the exact live ids and returns the bound triple; unmatched legs carry their reason", async () => {
    const res = await bookAccumulator([
      pick({ bookAs: ba("Handicap", "hcp=-0.5", "Away (+0.5)"), odds: 1.75 }),
      pick({ bookAs: ba("Goal Bounds", "", "3-5+"), odds: 1.85 }),
      pick({ bookAs: ba("Over/Under", "total=4.5", "Over 4.5"), odds: 3.2 }),
    ]);
    expect(res.code).toBe("EXACT1");
    expect(res.bookedLegs).toHaveLength(2);
    expect(res.bookedLegs[0]).toMatchObject({
      boundMarket: "Handicap",
      boundSpecifier: "hcp=-0.5",
      boundOutcome: "Away (+0.5)",
      boundOutcomeId: "1715",
    });
    expect(posted[0]).toEqual({
      selections: [
        {
          eventId: EVENT_ID,
          gameId: "55501",
          marketId: "16",
          specifier: "hcp=-0.5",
          outcomeId: "1715",
          odds: 1.75,
        },
        {
          eventId: EVENT_ID,
          gameId: "55501",
          marketId: "450001",
          specifier: "",
          outcomeId: "2",
          odds: 1.85,
        },
      ],
    });
    expect(res.unmatched).toHaveLength(1);
    expect(res.unmatched[0]?.unmatchedReason).toBe("BOOK_AS_NOT_OFFERED");
  });

  it("when nothing binds, every unmatched leg is still returned with its reason", async () => {
    const res = await bookAccumulator([
      pick({ bookAs: ba("Over/Under", "total=4.5", "Over 4.5") }),
      pick({ eventId: undefined, bookAs: ba("1X2", "", "Home") }),
    ]);
    expect(res.code).toBeNull();
    expect(res.unmatched.map((u) => u.unmatchedReason)).toEqual([
      "BOOK_AS_NOT_OFFERED",
      "no_event_id",
    ]);
  });
});
