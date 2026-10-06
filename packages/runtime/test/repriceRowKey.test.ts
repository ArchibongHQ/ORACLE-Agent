/** [Phase 6 R8 — review fix] The re-price join key.
 *
 * THE DEFECT THIS PINS
 * --------------------
 * The pipeline re-joins the live re-price to the board with a row identity. It
 * used to build that key as `${eventId}|${market}|${marketType}` — but read the
 * `eventId` half from the MAPPED row (`eventId: … ?? null`, so the template
 * literal produced the string `"null"`) on one side, and from the RAW board row
 * (an ABSENT `eventId` key, so it produced `"undefined"`) on the other.
 *
 * `"null|…"` never equals `"undefined|…"`. Every board row without an `eventId`
 * was therefore filtered out of the merged set — silently deleted from the
 * slips, the caption, the HTML and booking — even though `repriceBoardRows` had
 * explicitly KEPT it and reported `fetch-failed` rather than a drop. The
 * `repriceCensus.dropped` list was EMPTY, so the artifact said nothing was lost
 * while the board had just been emptied.
 *
 * On the committed golden board (docs/evidence/golden/2026-10-04/
 * ts_board_2026-10-04.json) all 12 rows carry NO `eventId`, so the merge took
 * 12 rows in and produced 0 out. That is the precise failure `repriceBoardRows`
 * documents ("a network blip must not silently delete picks") and exists to
 * prevent — introduced by the very feature written to add it.
 *
 * WHY IT SURVIVED THE ORIGINAL SUITE: `test/reprice.test.ts` tests
 * `repriceBoardRows` in isolation, which never builds this key. The join lives
 * in `top39Pipeline`, and no test drove a pipeline run whose rows lacked
 * `eventId`.
 *
 * WHAT IS PINNED HERE
 * -------------------
 * 1. The key round-trips between a mapped row and the board row it came from,
 *    for every shape the board actually produces — including the eventId-less
 *    shape that broke it.
 * 2. Two DIFFERENT fixtures sharing a market label get different keys (the
 *    same golden board has four rows reading "Goal Bounds - Away 1-3").
 * 3. One fixture with two legs of the same family at different lines still gets
 *    two distinct keys.
 */
import { describe, expect, it } from "vitest";
import { repriceRowKey } from "../src/top39Pipeline.js";

/** What top39Pipeline builds as the RepriceRow (the `?? null` side). */
const asMapped = (c: Record<string, unknown>) => ({
  eventId: (c.eventId as string | undefined) ?? null,
  market: c.market as string,
  marketType: (c.marketType as string | undefined) ?? null,
  home: c.home as string,
  away: c.away as string,
});

describe("repriceRowKey — the join must not delete rows", () => {
  it("round-trips a board row that carries NO eventId", () => {
    // THE regression. Absent key on the board row, `null` on the mapped row.
    const board = { home: "A", away: "B", market: "Over 2.5 Goals", marketType: "over25" };
    expect("eventId" in board).toBe(false);
    expect(repriceRowKey(asMapped(board))).toBe(repriceRowKey(board));
    // and it must not be the literal strings that collided before
    const k = repriceRowKey(board);
    expect(k.startsWith("undefined")).toBe(false);
    expect(k.startsWith("null|")).toBe(false);
    expect(k).toBe("A|B|Over 2.5 Goals|over25");
  });

  it("round-trips when eventId is present on both sides", () => {
    const board = {
      home: "A",
      away: "B",
      market: "DNB Home",
      marketType: "dnb_home",
      eventId: "sr:match:1",
    };
    expect(repriceRowKey(asMapped(board))).toBe(repriceRowKey(board));
    expect(repriceRowKey(board)).toBe("sr:match:1|DNB Home|dnb_home");
  });

  it("round-trips an explicitly null eventId", () => {
    const board = { home: "A", away: "B", market: "X", marketType: "over25", eventId: null };
    expect(repriceRowKey(asMapped(board))).toBe(repriceRowKey(board));
  });

  it("separates two fixtures sharing a market label", () => {
    // Four rows on the golden 2026-10-04 board read exactly this market.
    const one = {
      home: "Enyimba",
      away: "Plateau United",
      market: "Goal Bounds - Away 1-3",
      marketType: "gb_away_1_3",
    };
    const two = {
      home: "Chacarita Juniors",
      away: "CA Patronato",
      market: "Goal Bounds - Away 1-3",
      marketType: "gb_away_1_3",
    };
    expect(repriceRowKey(one)).not.toBe(repriceRowKey(two));
    expect(repriceRowKey(asMapped(one))).not.toBe(repriceRowKey(asMapped(two)));
  });

  it("separates two legs of one fixture at different lines", () => {
    const a = {
      home: "A",
      away: "B",
      market: "AH Home -0.5",
      marketType: "ah_home_minus05",
      eventId: "e1",
    };
    const b = {
      home: "A",
      away: "B",
      market: "AH Home -1",
      marketType: "ah_home_minus1",
      eventId: "e1",
    };
    expect(repriceRowKey(a)).not.toBe(repriceRowKey(b));
  });

  it("prefers eventId over the team pair when both are present", () => {
    // Two fixtures sharing a name but not an eventId (R13) must stay distinct.
    const senior = {
      home: "Montenegro",
      away: "Armenia",
      market: "X",
      marketType: "over25",
      eventId: "sr:1",
    };
    const u21 = {
      home: "Montenegro",
      away: "Armenia",
      market: "X",
      marketType: "over25",
      eventId: "sr:2",
    };
    expect(repriceRowKey(senior)).not.toBe(repriceRowKey(u21));
    // With NEITHER, the key is the explicit fixture-pair form — asserted against
    // the literal so the test discriminates. (Comparing two identical object
    // literals, as this used to, could only fail if the function were
    // nondeterministic, which is not a property of the key.)
    const pairKey = repriceRowKey({
      home: "Montenegro",
      away: "Armenia",
      market: "X",
      marketType: "over25",
    });
    expect(pairKey).toBe("Montenegro|Armenia|X|over25");
    // ...and that pair-keyed form is NOT what the eventId-bearing rows produce,
    // which is the whole reason eventId is read first.
    expect(pairKey).not.toBe(repriceRowKey(senior));
    expect(pairKey).not.toBe(repriceRowKey(u21));
  });

  it("the merge is LOSSLESS for a whole board of eventId-less rows", () => {
    // The end-to-end shape of the original bug: in N, out N.
    const board = [
      { home: "A", away: "B", market: "Over 2.5 Goals", marketType: "over25", bookOdds: 1.92 },
      { home: "C", away: "D", market: "Over 2.5 Goals", marketType: "over25", bookOdds: 1.22 },
      {
        home: "E",
        away: "F",
        market: "Goal Bounds - Away 1-3",
        marketType: "gb_away_1_3",
        bookOdds: 1.57,
      },
      {
        home: "G",
        away: "H",
        market: "Over 2.5 Goals",
        marketType: "over25",
        bookOdds: 2.1,
        eventId: "sr:9",
      },
    ];
    const kept = new Set(board.map((c) => repriceRowKey(asMapped(c))));
    const survivors = board.filter((c) => kept.has(repriceRowKey(c)));
    expect(survivors).toHaveLength(board.length);
    // every row's live price must resolve back to ITS OWN row, not a sibling's
    const liveByRow = new Map(
      board.map((c) => [
        repriceRowKey(asMapped(c)),
        { ...c, liveOdds: (c.bookOdds as number) - 0.1 },
      ])
    );
    for (const c of board) {
      expect(liveByRow.get(repriceRowKey(c))?.liveOdds).toBe((c.bookOdds as number) - 0.1);
    }
  });
});
