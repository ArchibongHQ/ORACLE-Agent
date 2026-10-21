/** [2026-10-11 W5b — ORACLE method §10 / D19] The FIVE booking codes and the
 *  delivery caption.
 *
 *  What these tests exist to prevent:
 *   - the runtime re-deciding slip membership (the Python method owns it; the
 *     runtime only turns the method's ordered lists into legs and checks them);
 *   - the delivered ticket list drifting away from exactly BANKERS, GOALS,
 *     GOALRICH, ACCA39, FULL;
 *   - a verifier-DROPped or board-removed fixture surviving on a slip;
 *   - a slip over its ceiling (Bankers 6, 39-leg slips) or over 12 legs of one
 *     cap_type;
 *   - a code reaching the HTML but not the Telegram caption, or the caption losing
 *     the verifier status line;
 *   - a caption over Telegram's 1024-character limit on a fat day.
 *
 *  Replaced vs the pre-W5b file (and why): the "exactly six booking codes", "ACCA
 *  Builder", "Supported (5th) slip", "concentration cap", "lean (6th) code",
 *  directionOf / lean-band tests all pinned TS membership rules (goals/DC buckets,
 *  EV floors, 60% direction cap, supported/lean codes) that no longer exist: the
 *  method file is the only source of membership now. The push-share grammar,
 *  pushProbOf, caption-format and NO-BET-caption tests are kept (re-pointed at the
 *  five kinds where they named the old ones).
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { afterEach, describe, expect, it } from "vitest";
import {
  CAPTION_MAX_CHARS,
  CAPTION_SLIP_NAMES,
  type CaptionSlip,
  formatCaptionDate,
  formatDeliveryCaption,
  formatNoBetCaption,
  formatOneIn,
} from "../src/deliveryCaption.js";
import {
  type ActiveMethod,
  BOOKING_CODE_MAX_LEGS,
  type BookingCode,
  buildBookingCodes,
  buildMethodSlipCodes,
  buildSlipPolicy,
  buildSlipTicketPicks,
  getActiveMethod,
  isDisplayKind,
  isGoalMarketType,
  isLongShotKind,
  isPushCapableMarketType,
  MAX_SAME_CAP_TYPE_PER_SLIP,
  type MethodCandidateLike,
  type MethodFileLike,
  type MethodRecordLike,
  type MethodSlipEntry,
  methodLegIndex,
  methodLegKey,
  methodSlipMetaOf,
  methodSlipsOf,
  parseBookLongShots,
  pushProbOf,
  SLIP_KINDS,
  SLIP_KINDS_DISPLAY,
  SLIP_KINDS_LEGACY,
  SLIP_MAX_LEGS,
  SLIP_NAMES,
  type SlipRow,
  setActiveMethod,
  shouldBookSlip,
  slipCeiling,
  slipFairJoint,
} from "../src/slipPolicy.js";

afterEach(() => {
  setActiveMethod(null);
});

// ── [Phase 6 R7] the push-capable market-type grammar ────────────────────────
// `isPushCapableMarketType` is ~40 lines of hand-rolled digit decoding whose own
// docstring names the exact bug the engine fixed on 2026-10-05 ("a first-digit +
// the-rest split would read `over05` as 5"). It had NO direct test: the reprice
// suite only STUBBED it, so deleting the function outright would have left every
// suite green. This table is the cheap pin.
describe("Phase 6 R7 — push-capable digit grammar", () => {
  it("decodes whole/quarter rungs and refuses half rungs", () => {
    const T: [string, boolean][] = [
      // DNB — always push-capable
      ["dnb_home", true],
      ["dnb_away", true],
      ["DNB_HOME", true],
      // totals: whole + quarter push, half does not
      ["over20", true],
      ["over30", true],
      ["over225", true],
      ["under20", true],
      ["over05", false],
      ["over15", false],
      ["over25", false],
      ["over35", false],
      ["under25", false],
      ["under15", false],
      // team totals + half + corners
      ["team_home_over20", true],
      ["team_home_over225", true],
      ["team_home_over15", false],
      ["team_away_over20", true],
      ["fh_over20", true],
      ["sh_over20", true],
      // AH ladder is keyed in DIGITS, decoded through the engine's own table, whose
      // values are 0.25/0.5/0.75/1/1.5/2/2.25/3/3.5. Push-capable = the WHOLE
      // rungs (1, 2, 3) and the QUARTER rungs (0.25, 0.75, 2.25); the half rungs
      // (0.5, 1.5, 3.5) are settled outright by the half-goal. Note "25" decodes
      // to 2.25 — a quarter — not 2.5.
      ["ah_home_minus1", true],
      ["ah_away_plus1", true],
      ["ah_home_minus2", true],
      ["ah_away_plus3", true],
      ["ah_home_minus025", true],
      ["ah_away_plus075", true],
      ["ah_home_minus25", true],
      ["ah_home_minus05", false],
      ["ah_home_minus15", false],
      ["ah_away_plus35", false],
      // outright markets have no push at all
      ["dc_1x", false],
      ["dc_12", false],
      ["gb_home_1_3", false],
      ["match_result_home", false],
      // unknown / empty never guesses
      ["", false],
      ["nonsense", false],
      ["corners_over_9_5", false],
    ];
    for (const [mt, want] of T) expect(isPushCapableMarketType(mt), mt).toBe(want);
  });
});

// ── [Phase 6 R7] the push share, recovered from the shipped EV ────────────────
// `pushProbOf` is the load-bearing input to BOTH the booking EV rule (R7) and
// the re-price floor. `toLeg` calls it for every row, so a bug here silently
// changes every slip leg. Its guard branches had no coverage.
describe("Phase 6 R7 — pushProbOf", () => {
  it("recovers exactly the share the engine bet on", () => {
    // ev = p·odds − 1 − π·(odds − 1) with p=0.6, odds=2.2, π=0.2
    const ev = 0.6 * 2.2 - 1 - 0.2 * (2.2 - 1);
    expect(pushProbOf({ marketType: "dnb_home", pShip: 0.6, evShip: ev, odds: 2.2 })).toBeCloseTo(
      0.2,
      12
    );
  });

  it("clamps the recovered share to the leg's own p, never above", () => {
    const pi = pushProbOf({ marketType: "dnb_away", pShip: 0.4, evShip: -0.9, odds: 2.0 })!;
    expect(pi).toBeGreaterThan(0);
    expect(pi).toBeLessThanOrEqual(0.4);
  });

  it("refuses rather than clamping an inconsistent p/ev pair", () => {
    // ev ABOVE the outright figure implies a NEGATIVE π: refuse, do not clamp
    expect(pushProbOf({ marketType: "dnb_home", pShip: 0.6, evShip: 0.9, odds: 2.0 })).toBeNull();
    // no push share at all (ev exactly the outright figure)
    expect(pushProbOf({ marketType: "dnb_home", pShip: 0.6, evShip: 0.2, odds: 2.0 })).toBeNull();
  });

  it("returns null on every unusable row rather than guessing", () => {
    expect(pushProbOf({ marketType: "dnb_home", pShip: 0, evShip: 0.1, odds: 2.0 })).toBeNull();
    expect(pushProbOf({ marketType: "dnb_home", pShip: 0.6, evShip: 0.1, odds: 1.0 })).toBeNull();
    expect(pushProbOf({ marketType: "dnb_home", odds: 2.0 })).toBeNull();
    expect(pushProbOf({ marketType: "dnb_home", pShip: 0.6, odds: 2.0 })).toBeNull();
    // a market that cannot push is never given one
    expect(pushProbOf({ marketType: "over25", pShip: 0.6, evShip: 0.1, odds: 2.0 })).toBeNull();
    // no marketType ⇒ no push semantics ⇒ never guess
    expect(pushProbOf({ marketType: "", pShip: 0.6, evShip: 0.1, odds: 2.0 })).toBeNull();
    expect(pushProbOf({ pShip: 0.6, evShip: 0.1, odds: 2.0 })).toBeNull();
  });
});

// ── [Phase 6] the concentration cap's direction classifier ───────────────────
// A ~40-branch classifier that decides what the owner-approved 60% cap counts.
// ── W5b: the five method slips ───────────────────────────────────────────────

/** A method candidate (spec §12 shape, only the keys the slips read). */
const cand = (over: Partial<MethodCandidateLike> = {}): MethodCandidateLike => ({
  type_key: "over25",
  cat: "Over/Under",
  side: "Over 2.5",
  cap_type: "over25",
  contract_market_type: "over25",
  odds: 1.9,
  fair: 0.5,
  p: 0.6,
  tier: "STRONG",
  green: ["Season", "Recent5"],
  ...over,
});

/** One fixture record whose pick is `pick` (and optional extra candidates). */
const rec = (
  i: number,
  pick: MethodCandidateLike = cand(),
  candidates: MethodCandidateLike[] = []
): MethodRecordLike => ({
  eventId: `sr:match:${i}`,
  home: `Home ${i}`,
  away: `Away ${i}`,
  league: `League ${i}`,
  kickoff_utc: "2026-10-02T20:00:00Z",
  pick,
  candidates,
});

const entry = (i: number, typeKey = "over25", tier = "STRONG"): MethodSlipEntry => ({
  eventId: `sr:match:${i}`,
  type_key: typeKey,
  tier,
});

const range = (n: number, from = 1): number[] => Array.from({ length: n }, (_, k) => from + k);

/** n distinct fixtures, cap types cycling over 8 so the 12-per-type cap is not what limits. */
function bigFile(n: number): MethodFileLike {
  const records = range(n).map((i) => {
    const cap = `cap${i % 8}`;
    return rec(i, cand({ type_key: `tk${i % 8}`, cap_type: cap, contract_market_type: "over25" }));
  });
  const all = range(n).map((i) => entry(i, `tk${i % 8}`));
  return { records, slips: { BANKERS: all, GOALS: all, GOALRICH: all, ACCA39: all, FULL: all } };
}

/** Build the five codes straight from a method file (no module slot involved). */
function codesOf(file: MethodFileLike, exclude?: Map<string, string>) {
  return buildMethodSlipCodes({
    slips: methodSlipsOf(file),
    legs: methodLegIndex(file),
    ...(exclude ? { exclude } : {}),
  });
}

const activeOf = (file: MethodFileLike, over: Partial<ActiveMethod> = {}): ActiveMethod => ({
  date: "2026-10-02",
  slips: methodSlipsOf(file),
  legs: methodLegIndex(file),
  boardEventIds: new Set((file.records ?? []).map((r) => r.eventId)),
  excluded: new Map(),
  ...over,
});

const boardRow = (r: MethodRecordLike): SlipRow => ({
  home: r.home,
  away: r.away,
  eventId: r.eventId,
  market: "Over 2.5",
});

describe("W5b — exactly five codes, membership from the method file", () => {
  it("the kinds, their names and ceilings are fixed", () => {
    expect([...SLIP_KINDS_LEGACY]).toEqual(["BANKERS", "GOALS", "GOALRICH", "ACCA39", "FULL"]);
    expect(SLIP_NAMES).toMatchObject({
      BANKERS: "Shortest-priced, all sources agree",
      GOALS: "Goals",
      GOALRICH: "Goal-rich",
      ACCA39: "ACCA 39",
      FULL: "Full board",
    });
    // [§16.11] The caption shows Bankers as "Shortest-priced, all sources agree"
    // (the data key BANKERS is unchanged); the other four names still match.
    expect(CAPTION_SLIP_NAMES.BANKERS).toBe("Shortest-priced, all sources agree");
    expect(SLIP_NAMES).toEqual(CAPTION_SLIP_NAMES);
    expect(SLIP_MAX_LEGS).toMatchObject({
      BANKERS: 6,
      GOALS: 39,
      GOALRICH: 39,
      ACCA39: 39,
      FULL: null,
    });
    expect(BOOKING_CODE_MAX_LEGS).toBe(39);
    expect(MAX_SAME_CAP_TYPE_PER_SLIP).toBe(12);
  });

  it("builds BANKERS, GOALS, GOALRICH, ACCA39, FULL in that order, legs in the METHOD's rank order", () => {
    const file: MethodFileLike = {
      records: range(5).map((i) => rec(i)),
      // deliberately NOT sorted by id, EV or anything: membership/order is the method's
      slips: {
        BANKERS: [entry(4), entry(2)],
        GOALS: [entry(5), entry(1), entry(3)],
        GOALRICH: [entry(3), entry(4), entry(1)],
        ACCA39: [entry(2), entry(5), entry(4), entry(1)],
        FULL: [entry(1), entry(2), entry(3), entry(4), entry(5)],
      },
    };
    const { codes, omissions } = codesOf(file);
    expect(omissions).toEqual([]);
    expect(codes.map((c) => c.kind)).toEqual(["BANKERS", "GOALS", "GOALRICH", "ACCA39", "FULL"]);
    const ids = (k: string): string[] =>
      (codes.find((c) => c.kind === k)?.legs ?? []).map((l) => l.eventId ?? "");
    expect(ids("BANKERS")).toEqual(["sr:match:4", "sr:match:2"]);
    expect(ids("GOALS")).toEqual(["sr:match:5", "sr:match:1", "sr:match:3"]);
    expect(ids("GOALRICH")).toEqual(["sr:match:3", "sr:match:4", "sr:match:1"]);
    expect(ids("ACCA39")).toEqual(["sr:match:2", "sr:match:5", "sr:match:4", "sr:match:1"]);
    expect(ids("FULL")).toHaveLength(5);
    expect(codes.map((c) => c.label)).toEqual([
      "Shortest-priced, all sources agree (2)",
      "Goals (3)",
      "Goal-rich (3)",
      "ACCA 39 (4)",
      "Full board (5)",
    ]);
  });

  it("never adds a leg the method did not list (no recomputed membership)", () => {
    const file: MethodFileLike = {
      records: range(4).map((i) => rec(i, cand({ odds: 1.5 + i }))),
      slips: {
        BANKERS: [entry(1)],
        GOALS: [entry(1)],
        GOALRICH: [],
        ACCA39: [entry(1)],
        FULL: [entry(1)],
      },
    };
    const { codes, omissions } = codesOf(file);
    expect(codes.flatMap((c) => c.legs.map((l) => l.eventId))).toEqual(Array(4).fill("sr:match:1"));
    expect(omissions).toEqual(["GOALRICH: the method listed no qualifying legs today"]);
  });

  it("a GOALS entry can name a fixture's alternative candidate, not its board pick", () => {
    const alt = cand({
      type_key: "over15",
      side: "Over 1.5",
      contract_market_type: "over15",
      odds: 1.3,
    });
    const file: MethodFileLike = {
      records: [rec(1, cand(), [alt])],
      slips: { GOALS: [entry(1, "over15")], FULL: [entry(1, "over25")] },
    };
    const { codes } = codesOf(file);
    expect(codes.find((c) => c.kind === "GOALS")?.legs[0]).toMatchObject({
      market: "Over 1.5",
      marketType: "over15",
      odds: 1.3,
      typeKey: "over15",
    });
    expect(codes.find((c) => c.kind === "FULL")?.legs[0]?.market).toBe("Over 2.5");
  });

  it("market label rule: full-time total = its side; other categories = '<cat> <side>'", () => {
    const dc = cand({
      type_key: "dc_1x",
      cat: "Double Chance",
      side: "Home or Draw",
      cap_type: "dc",
      contract_market_type: "dc_1x",
      odds: 1.4,
    });
    const file: MethodFileLike = {
      records: [rec(1, dc)],
      slips: { FULL: [entry(1, "dc_1x")] },
    };
    expect(codesOf(file).codes[0]?.legs[0]?.market).toBe("Double Chance Home or Draw");
  });
});

describe("W5b — defensive checks (never membership)", () => {
  it("BANKERS is capped at 6 legs; the rest are reported in `dropped`, not silently lost", () => {
    const file = bigFile(8);
    const bankers = codesOf(file).codes.find((c) => c.kind === "BANKERS");
    expect(bankers?.legs).toHaveLength(6);
    expect(bankers?.dropped).toHaveLength(2);
    expect(bankers?.dropped?.[0]?.reason).toContain("6-leg ceiling for BANKERS");
  });

  it("GOALS / GOALRICH / ACCA39 are capped at 39 (§17.3: goals are NOT cut to 6); FULL has NO count limit (spec §10.6: 65 legs on 10-09)", () => {
    const codes = codesOf(bigFile(65)).codes;
    const n = (k: string): number => codes.find((c) => c.kind === k)?.legs.length ?? -1;
    expect(n("BANKERS")).toBe(6);
    expect(n("GOALS")).toBe(39);
    expect(n("GOALRICH")).toBe(39);
    expect(n("ACCA39")).toBe(39);
    expect(n("FULL")).toBe(65);
    expect(codes.find((c) => c.kind === "ACCA39")?.dropped).toHaveLength(26);
  });

  it("at most 12 legs of one cap_type per slip, in the method's own order", () => {
    const records = range(15).map((i) =>
      rec(i, cand({ cap_type: "over25", contract_market_type: "match_result" }))
    );
    const all = range(15).map((i) => entry(i));
    const file: MethodFileLike = { records, slips: { GOALS: all, FULL: all } };
    const full = codesOf(file).codes.find((c) => c.kind === "FULL");
    expect(full?.legs).toHaveLength(12);
    expect(full?.legs.map((l) => l.eventId)).toEqual(range(12).map((i) => `sr:match:${i}`));
    expect(full?.dropped?.map((d) => d.reason)).toEqual(
      Array(3).fill("cap_type over25 already holds 12 legs")
    );
  });

  it("[§17.3] goal markets are exempt from the 12-per-cap_type cap in every slip; other markets still are not", () => {
    const goalTypes = [
      "over25",
      "team_home_over15",
      "fh_over05",
      "sh_over15",
      "gb_match_3_5",
      "bh_under15_no",
    ];
    for (const mt of goalTypes) expect(isGoalMarketType(mt), mt).toBe(true);
    for (const mt of ["under25", "match_result", "dnb_home", "ah_home_plus05", "btts_yes", null]) {
      expect(isGoalMarketType(mt), String(mt)).toBe(false);
    }
    const records = range(20).map((i) => rec(i, cand({ cap_type: "over25" })));
    const all = range(20).map((i) => entry(i));
    const file: MethodFileLike = { records, slips: { GOALS: all, GOALRICH: all, FULL: all } };
    const codes = codesOf(file).codes;
    expect(codes.find((c) => c.kind === "GOALS")?.legs).toHaveLength(20);
    expect(codes.find((c) => c.kind === "FULL")?.legs).toHaveLength(20);
  });

  it("one leg per fixture per slip, no Under, no unpriced leg, no leg without a method record", () => {
    const under = cand({
      type_key: "under25",
      side: "Under 2.5",
      contract_market_type: "under25",
      cap_type: "under",
    });
    const file: MethodFileLike = {
      records: [rec(1), rec(2, under), rec(3, cand({ odds: 1 })), rec(4)],
      slips: {
        FULL: [entry(1), entry(1), entry(2, "under25"), entry(3), entry(99), entry(4)],
      },
    };
    const full = codesOf(file).codes.find((c) => c.kind === "FULL");
    expect(full?.legs.map((l) => l.eventId)).toEqual(["sr:match:1", "sr:match:4"]);
    const why = full?.dropped?.map((d) => d.reason) ?? [];
    expect(why[0]).toContain("second leg on one fixture");
    expect(why[1]).toContain("Under leg");
    expect(why[2]).toContain("unpriced");
    expect(why[3]).toContain("no candidate record");
  });

  it("Both Halves Under 1.5 No is an Over-type pick and stays on the slips; other BH Under lines stay Unders", () => {
    // 2026-10-11: the market label and the contract type used to be concatenated before the Under test, which
    // defeated isUnderDesc's whole-string exemption and dropped this pick from all five booked codes.
    const bh15 = cand({
      type_key: "Both Halves Under 1.5 No",
      cat: "Both Halves Under 1.5",
      side: "No",
      cap_type: "bh15",
      contract_market_type: "bh_under15_no",
    });
    const bh25 = cand({
      type_key: "Both Halves Under 2.5 No",
      cat: "Both Halves Under 2.5",
      side: "No",
      cap_type: "bh25",
      contract_market_type: "bh_under25_no",
    });
    const file: MethodFileLike = {
      records: [rec(1, bh15), rec(2, bh25)],
      slips: { FULL: [entry(1, "Both Halves Under 1.5 No"), entry(2, "Both Halves Under 2.5 No")] },
    };
    const full = codesOf(file).codes.find((c) => c.kind === "FULL");
    expect(full?.legs.map((l) => l.eventId)).toEqual(["sr:match:1"]);
    expect(full?.dropped?.map((d) => d.reason)).toEqual(["Under leg (owner rule 2 - never ships)"]);
  });

  it("an `exclude` entry (verifier DROP / removed from board) leaves every slip; the rest keep their order", () => {
    const file = bigFile(6);
    const { codes } = codesOf(file, new Map([["sr:match:2", "verifier DROP: METHOD_DISAGREE"]]));
    for (const c of codes) {
      expect(c.legs.map((l) => l.eventId)).not.toContain("sr:match:2");
    }
    const full = codes.find((c) => c.kind === "FULL");
    expect(full?.legs.map((l) => l.eventId)).toEqual([
      "sr:match:1",
      "sr:match:3",
      "sr:match:4",
      "sr:match:5",
      "sr:match:6",
    ]);
    expect(full?.dropped).toEqual([
      expect.objectContaining({
        fixture: "Home 2 v Away 2",
        reason: "verifier DROP: METHOD_DISAGREE",
      }),
    ]);
    // BANKERS (6 max) refills from its own list: 5 remaining of 6 listed
    expect(codes.find((c) => c.kind === "BANKERS")?.legs).toHaveLength(5);
  });

  it("an empty slip is omitted with a stated reason, never padded; all-dropped says so", () => {
    const file: MethodFileLike = {
      records: [rec(1)],
      slips: {
        BANKERS: [],
        GOALS: [entry(1)],
        GOALRICH: [entry(1)],
        ACCA39: [entry(1)],
        FULL: [entry(1)],
      },
    };
    const { codes, omissions } = codesOf(file, new Map([["sr:match:1", "gone"]]));
    expect(codes).toEqual([]);
    expect(omissions[0]).toBe("BANKERS: the method listed no qualifying legs today");
    expect(omissions[1]).toBe("GOALS: all 1 method legs were dropped (gone)");
  });

  it("methodSlipsOf ignores unknown slip names and malformed entries", () => {
    const file = {
      slips: {
        BANKERS: [{ eventId: "sr:match:1" }, null, { type_key: "x" }, 5],
        SUPPORTED: [{ eventId: "sr:match:2" }],
        GOALS: "nope",
      },
    } as unknown as MethodFileLike;
    expect(methodSlipsOf(file)).toEqual({ BANKERS: [{ eventId: "sr:match:1" }] });
  });
});

describe("W5b — leg maths", () => {
  it("combined odds = product; hit probability = product of p; EV is MULTIPLICATIVE (never a sum)", () => {
    const file: MethodFileLike = {
      records: [
        rec(1, cand({ odds: 2, p: 0.6, fair: 0.5 })),
        rec(2, cand({ odds: 1.5, p: 0.7, fair: 0.65 })),
      ],
      slips: { FULL: [entry(1), entry(2)] },
    };
    const full = codesOf(file).codes[0] as BookingCode;
    expect(full.combinedOdds).toBeCloseTo(3, 12);
    expect(full.hitProbModel).toBeCloseTo(0.42, 12);
    expect(full.hitProbFair).toBeCloseTo(0.325, 12);
    expect(full.evModel).toBeCloseTo(0.6 * 2 * (0.7 * 1.5) - 1, 12);
  });

  it("hitProbFair is null when any leg lacks a fair price (never invented)", () => {
    const file: MethodFileLike = {
      records: [rec(1), rec(2, cand({ fair: null }))],
      slips: { FULL: [entry(1), entry(2)] },
    };
    expect(codesOf(file).codes[0]?.hitProbFair).toBeNull();
  });

  it("threads the candidate's push share and tier onto the leg (SUPPORTED => track supported)", () => {
    const dnb = cand({
      type_key: "dnb_home",
      cat: "Draw No Bet",
      side: "Home",
      cap_type: "dnb",
      contract_market_type: "dnb_home",
      push: 0.25,
      tier: "SUPPORTED",
    });
    const file: MethodFileLike = {
      records: [rec(1, dnb)],
      slips: { ACCA39: [entry(1, "dnb_home", "SUPPORTED")] },
    };
    const leg = codesOf(file).codes[0]?.legs[0];
    expect(leg).toMatchObject({
      pushProb: 0.25,
      tier: "SUPPORTED",
      track: "supported",
      capType: "dnb",
    });
  });

  it("methodLegIndex keys by eventId|type_key and keeps the pick's tier/pivot over a duplicate candidate", () => {
    const pick = cand({ tier: "STRONG", pivot: { from_type_key: "under25" } });
    const file: MethodFileLike = { records: [rec(1, pick, [cand({ tier: "SUPPORTED" })])] };
    const leg = methodLegIndex(file).get(methodLegKey("sr:match:1", "over25"));
    expect(leg).toMatchObject({ tier: "STRONG", pivotedFrom: "under25" });
  });
});

describe("W5b — the active method slot and the board", () => {
  it("no method output => no codes and a stated omission for each of the eleven", () => {
    const policy = buildSlipPolicy([], "on");
    expect(policy.codes).toEqual([]);
    expect(policy.omissions).toHaveLength(11); // [§23.13] SLIP_KINDS = seven + four themed
    expect(policy.omissions?.[0]).toContain("method output unavailable");
    expect(getActiveMethod()).toBeNull();
  });

  it("buildSlipPolicy / buildBookingCodes agree, and the policy's legs are the union in code order", () => {
    const file = bigFile(4);
    setActiveMethod(activeOf(file));
    const rows = (file.records ?? []).map(boardRow);
    const policy = buildSlipPolicy(rows, "on");
    expect(policy.mode).toBe("on");
    expect(policy.codes.map((c) => c.kind)).toEqual([...SLIP_KINDS_LEGACY]);
    expect(policy.legs).toHaveLength(policy.codes.reduce((t, c) => t + c.legs.length, 0));
    expect(buildBookingCodes(rows).map((c) => c.legs.length)).toEqual(
      policy.codes.map((c) => c.legs.length)
    );
  });

  it("a fixture removed from the board after the engine handed it over (re-price / safety blacklist) leaves every slip", () => {
    const file = bigFile(4);
    setActiveMethod(activeOf(file));
    const rows = (file.records ?? []).filter((r) => r.eventId !== "sr:match:3").map(boardRow);
    const policy = buildSlipPolicy(rows, "on");
    expect(policy.legs.map((l) => l.eventId)).not.toContain("sr:match:3");
    const full = policy.codes.find((c) => c.kind === "FULL");
    expect(full?.dropped?.[0]?.reason).toContain("removed from the board");
  });

  it("opts.exclude and the active slot's verifier exclusions both apply", () => {
    const file = bigFile(4);
    setActiveMethod(activeOf(file, { excluded: new Map([["sr:match:1", "verifier DROP: x"]]) }));
    const rows = (file.records ?? []).map(boardRow);
    const policy = buildSlipPolicy(rows, "on", { exclude: new Set(["sr:match:2"]) });
    const ids = new Set(policy.legs.map((l) => l.eventId));
    expect(ids.has("sr:match:1")).toBe(false);
    expect(ids.has("sr:match:2")).toBe(false);
    expect(ids.has("sr:match:3")).toBe(true);
  });

  it("an explicit `method` option overrides the slot", () => {
    const file = bigFile(2);
    const rows = (file.records ?? []).map(boardRow);
    expect(buildBookingCodes(rows, 39, { method: activeOf(file) })).toHaveLength(5);
    expect(buildBookingCodes(rows, 39, { method: null })).toEqual([]);
  });

  it("buildSlipTicketPicks joins legs into bookable picks and skips banned events", () => {
    const file = bigFile(3);
    const full = codesOf(file).codes.find((c) => c.kind === "FULL") as BookingCode;
    const { picks, unmatchedLegs } = buildSlipTicketPicks(
      full.legs,
      new Map(),
      (id) => id === "sr:match:2"
    );
    expect(picks.map((p) => p.eventId)).toEqual(["sr:match:1", "sr:match:3"]);
    expect(unmatchedLegs).toBe(1);
    expect(picks[0]).toMatchObject({ home: "Home 1", away: "Away 1", odds: 1.9, modelProb: 0.6 });
  });
});

// ── B3: the caption carries the five codes (R3) + the verifier line (D20e) ────
describe("B3 — the caption carries the five codes and the verifier status", () => {
  const base = {
    date: "2026-10-02",
    picks: 14,
    maxPicks: 39,
    valueCount: 9,
    bankerCount: 4,
    pivotCount: 1,
  };
  const fiveCodes: CaptionSlip[] = [
    { kind: "BANKERS", label: "Bankers (5)", legs: 5, combinedOdds: 5.1, code: "ABC123" },
    { kind: "GOALS", label: "Goals (12)", legs: 12, combinedOdds: 38.4, code: "DEF456" },
    { kind: "GOALRICH", label: "Goal-rich (9)", legs: 9, combinedOdds: 14.2, code: "GHI789" },
    { kind: "ACCA39", label: "ACCA 39 (39)", legs: 39, combinedOdds: 912.5, code: "JKL012" },
    { kind: "FULL", label: "Full board (65)", legs: 65, combinedOdds: 5120.9, code: "MNO345" },
  ];

  it("prints all five codes with slip name, leg count and odds, in order (same text as the booking ticket label)", () => {
    const caption = formatDeliveryCaption({
      ...base,
      slips: fiveCodes,
      bestValue: { fixture: "Eldense v Oviedo", market: "Oviedo AH +0.5", odds: 1.52, ev: 0.068 },
      dataHealth: "xg 172/224 · goals 151/224",
      coverageAlerts: 0,
      yesterday: { wins: 8, losses: 3, pushes: 1, roi: 0.062 },
      verifierStatus: "ALL CHECKS PASS",
    });
    const order = ["ABC123", "DEF456", "GHI789", "JKL012", "MNO345"].map((c) => caption.indexOf(c));
    expect(order.every((i) => i > 0)).toBe(true);
    expect([...order].sort((a, b) => a - b)).toEqual(order);
    expect(caption).toContain("Shortest-priced, all sources agree (5) — ABC123 · @5.10");
    expect(caption).toContain("Goals (12) — DEF456");
    expect(caption).toContain("Goal-rich (9) — GHI789");
    expect(caption).toContain("ACCA 39 (39) — JKL012");
    expect(caption).toContain("Full board (65) — MNO345");
    expect(caption).toContain("Verifier: ALL CHECKS PASS");
    expect(caption).toContain("Eldense v Oviedo");
    expect(caption).toContain("EV +6.8%");
    expect(caption).toContain("xg 172/224");
    expect(caption).toContain("coverage alerts: none");
    expect(caption).toContain("8W 3L 1P · ROI +6.2%");
  });

  it.each([
    ["ALL CHECKS PASS"],
    ["2 dropped"],
    ["UNVERIFIED (verifier timeout)"],
    ["3 labelled ENGINE_MISMATCH"],
  ])("verifier line reads '%s'", (status) => {
    const caption = formatDeliveryCaption({ ...base, slips: fiveCodes, verifierStatus: status });
    expect(caption).toContain(`Verifier: ${status}`);
    // sits right under the codes
    expect(caption.indexOf("Verifier:")).toBeGreaterThan(caption.indexOf("MNO345"));
  });

  it("no verifier line when no verifier ran (display-only callers)", () => {
    expect(formatDeliveryCaption({ ...base, slips: fiveCodes })).not.toContain("Verifier:");
  });

  it("states the ceiling and the counts in the headline", () => {
    const caption = formatDeliveryCaption({ ...base, slips: [] });
    expect(caption).toContain("14 picks (max 39)");
    // "banker selection", not "banker": J1 bans the bare word as internal
    // jargon and test/captionSte.test.ts holds the caption to that.
    expect(caption).toContain("9 value · 4 banker selection · 1 AH-pivot");
  });

  it("a code with no booking renders 'not booked' with its reason", () => {
    const caption = formatDeliveryCaption({
      ...base,
      slips: [
        { kind: "GOALRICH", label: "Goal-rich (0)", legs: 0, code: null, reason: "booking failed" },
      ],
    });
    expect(caption).toContain("Goal-rich (0) — not booked (booking failed)");
  });

  it("a code the method left empty renders 'no qualifying legs today' with no code", () => {
    const caption = formatDeliveryCaption({
      ...base,
      slips: [
        {
          kind: "BANKERS",
          label: "Bankers (0)",
          legs: 0,
          code: null,
          omitted: "the method listed no qualifying legs today",
        },
      ],
    });
    expect(caption).toContain("Shortest-priced, all sources agree (0) — no qualifying legs today");
  });

  it("stays under Telegram's 1024-char limit on a fat day with long team names; codes and verifier line survive", () => {
    const long = "Verein für Fußball超额 Sankt Pölten Großgespenster FC 1999";
    const caption = formatDeliveryCaption({
      ...base,
      picks: 39,
      slips: fiveCodes,
      bestValue: { fixture: `${long} v ${long}`, market: long, odds: 1.15, ev: 0.001 },
      dataHealth: "xg 172/224 · goals 151/224 · h2h 180/224",
      coverageAlerts: 3,
      analystStatus: "on",
      yesterday: { wins: 39, losses: 39, pushes: 39, roi: -1 },
      verifierStatus: "ALL CHECKS PASS",
    });
    expect(caption.length).toBeLessThanOrEqual(CAPTION_MAX_CHARS);
    for (const code of ["ABC123", "DEF456", "GHI789", "JKL012", "MNO345"]) {
      expect(caption).toContain(code);
    }
    expect(caption).toContain("Verifier: ALL CHECKS PASS");
  });

  it("states the analyst status when stamped and omits it otherwise", () => {
    expect(formatDeliveryCaption({ ...base, slips: [], analystStatus: "partial" })).toContain(
      "Analyst: partial"
    );
    expect(formatDeliveryCaption({ ...base, slips: [] })).not.toContain("Analyst:");
  });

  it("flags a single-engine day", () => {
    const caption = formatDeliveryCaption({ ...base, slips: [], singleEngine: true });
    expect(caption).toContain("⚠ single-engine day");
  });

  it("formats the date without a host-timezone shift", () => {
    expect(formatCaptionDate("2026-10-02")).toBe("Fri 2 Oct 2026");
    expect(formatCaptionDate("2026-01-01")).toBe("Thu 1 Jan 2026");
  });

  it("surfaces coverage alerts when there are any", () => {
    const caption = formatDeliveryCaption({
      ...base,
      slips: [],
      dataHealth: "xg 172/224",
      coverageAlerts: 2,
    });
    expect(caption).toContain("coverage alerts: 2");
  });
});

describe("B4 — the NO-BET day", () => {
  it("is a stated, successful delivery — not a failure and not an empty report", () => {
    const caption = formatNoBetCaption({
      date: "2026-10-02",
      fixturesConsidered: 224,
      nearMisses: 10,
    });
    expect(caption).toContain("NO BET today");
    // "the minimum", not "the bars": J1 bans "bar"/"bars" as internal jargon.
    expect(caption).toContain("0 cleared the minimum");
    expect(caption).toContain("224");
    expect(caption).toContain("10 near-misses inside");
  });
});
describe("D20a — the engine-failure NO-BET caption", () => {
  it("says the engine failed, that nothing was invented and that the operator was alerted", () => {
    const caption = formatNoBetCaption({
      date: "2026-10-02",
      fixturesConsidered: 0,
      nearMisses: 0,
      engineFailure: "exit 4 (crash)",
    });
    expect(caption).toContain("NO BET - engine failure (exit 4 (crash))");
    expect(caption).toContain("no picks were invented, operator alerted");
    expect(caption).not.toContain("near-misses");
  });
});

// ── §17.3: optional long shots, slips_meta, caption wording ──────────────────
describe("§17.3 — optional long shots and slips_meta", () => {
  it("parseBookLongShots accepts on|true|1|yes (any case) and nothing else", () => {
    for (const v of ["on", "ON", "true", "1", "yes", " Yes "])
      expect(parseBookLongShots(v)).toBe(true);
    for (const v of [undefined, "", "off", "0", "false", "no", "maybe"]) {
      expect(parseBookLongShots(v)).toBe(false);
    }
  });

  it("only ACCA39 and FULL are long shots; they book on the env alone, whatever slips_meta says", () => {
    expect(SLIP_KINDS_LEGACY.filter(isLongShotKind)).toEqual(["ACCA39", "FULL"]);
    expect(shouldBookSlip("ACCA39", { book_by_default: true }, false)).toBe(false);
    expect(shouldBookSlip("FULL", undefined, false)).toBe(false);
    expect(shouldBookSlip("FULL", undefined, true)).toBe(true);
    expect(shouldBookSlip("GOALS", undefined, false)).toBe(true);
    expect(shouldBookSlip("BANKERS", { book_by_default: true }, false)).toBe(true);
    expect(shouldBookSlip("GOALRICH", { book_by_default: false }, true)).toBe(false);
  });

  it("a themed slip with book_by_default=false is not booked and not delivered", () => {
    for (const kind of ["HALVES", "DEFENCE", "RESULTS", "SPECIALS"] as const) {
      expect(shouldBookSlip(kind, { book_by_default: false }, true)).toBe(false);
      expect(shouldBookSlip(kind, { book_by_default: true }, false)).toBe(true);
      expect(shouldBookSlip(kind, undefined, false)).toBe(true);
    }
  });

  // [2026-10-21 owner ruling — EVERY category books] The contract is the source of
  // truth, so this reads it rather than restating it: every kind the engine can
  // draw is bookable EXCEPT the display-only ones, and the runtime's display list
  // is the contract's. The bug this locks: on 2026-10-21 the card carried four
  // codes out of ten slips that produced legs — HALVES had six legs and shipped
  // no code because `slips.booked` still said false.
  it("every contract kind books by default except the display-only ones", () => {
    const contract = JSON.parse(
      readFileSync(resolve(import.meta.dirname, "../../../contract/method_params.json"), "utf8")
    ) as {
      slips: { booked: Record<string, boolean>; display_only: { kinds: string[] } };
    };
    const kinds = Object.keys(contract.slips.booked).filter((k) => !k.startsWith("_"));
    const display = contract.slips.display_only.kinds;
    expect(display).toEqual([...SLIP_KINDS_DISPLAY]);
    for (const kind of kinds) {
      if (display.includes(kind)) {
        expect(isDisplayKind(kind)).toBe(true);
        expect(contract.slips.booked[kind]).toBe(false); // never a fifth code
        expect(shouldBookSlip(kind, { book_by_default: false }, true)).toBe(false);
      } else {
        expect(contract.slips.booked[kind]).toBe(true);
        expect(shouldBookSlip(kind, { book_by_default: true }, false)).toBe(true);
      }
    }
    for (const kind of SLIP_KINDS) expect(display).not.toContain(kind);
    expect(kinds).toEqual(expect.arrayContaining([...SLIP_KINDS]));
  });

  it("slips_meta.max_legs tightens a ceiling and never loosens it", () => {
    expect(slipCeiling("BANKERS", { max_legs: 4 })).toBe(4);
    expect(slipCeiling("BANKERS", { max_legs: 9 })).toBe(6);
    expect(slipCeiling("GOALS", undefined)).toBe(39);
    expect(slipCeiling("GOALRICH", { max_legs: 39 })).toBe(39);
    expect(slipCeiling("FULL", undefined)).toBeNull();
    expect(slipCeiling("FULL", { max_legs: 20 })).toBe(20);
    const file: MethodFileLike = {
      ...bigFile(8),
      slips_meta: { BANKERS: { max_legs: 3 }, FULL: {} },
    };
    expect(methodSlipMetaOf(file)).toEqual({ BANKERS: { max_legs: 3 }, FULL: {} });
    const out = buildMethodSlipCodes({
      slips: methodSlipsOf(file),
      slipMeta: methodSlipMetaOf(file),
      legs: methodLegIndex(file),
    });
    expect(out.codes.find((c) => c.kind === "BANKERS")?.legs).toHaveLength(3);
    expect(out.codes.find((c) => c.kind === "BANKERS")?.dropped?.[0]?.reason).toContain(
      "3-leg ceiling"
    );
    expect(out.codes.find((c) => c.kind === "ACCA39")?.optionalLongShot).toBe(true);
    expect(out.codes.find((c) => c.kind === "GOALS")?.optionalLongShot).toBeUndefined();
  });

  it("market-fair chance comes from the legs, else from slips_meta.fair_joint", () => {
    const withFair = codesOf(bigFile(3)).codes[0] as BookingCode;
    expect(slipFairJoint(withFair, { fair_joint: 0.5 })).toBe(withFair.hitProbFair);
    expect(slipFairJoint({ hitProbFair: null }, { fair_joint: 0.002 })).toBe(0.002);
    expect(slipFairJoint({ hitProbFair: null }, undefined)).toBeNull();
  });
});

describe("§17.3 — the caption lists booked codes first, then the optional long shots", () => {
  const base = {
    date: "2026-10-12",
    picks: 7,
    maxPicks: 39,
    valueCount: 5,
    bankerCount: 2,
    pivotCount: 0,
  };
  const slips: CaptionSlip[] = [
    { kind: "BANKERS", label: "Bankers (4)", legs: 4, combinedOdds: 5.1, code: "ABC123" },
    { kind: "GOALS", label: "Goals (6)", legs: 6, combinedOdds: 12.4, code: "DEF456" },
    { kind: "GOALRICH", label: "Goal-rich (5)", legs: 5, combinedOdds: 9.2, code: "GHI789" },
    {
      kind: "ACCA39",
      label: "ACCA 39 (31)",
      legs: 31,
      code: null,
      optionalLongShot: true,
      marketFair: 1 / 5200,
    },
    {
      kind: "FULL",
      label: "Full board (44)",
      legs: 44,
      code: null,
      optionalLongShot: true,
      marketFair: 2.5e-14,
    },
  ];

  it("prints 'optional long shot — not booked' with the market chance and no code", () => {
    const caption = formatDeliveryCaption({ ...base, slips, verifierStatus: "ALL CHECKS PASS" });
    const lines = caption.split("\n");
    expect(lines).toContain("🎟 ACCA 39 (31) — optional long shot — not booked · market 1 in 5,200");
    expect(lines).toContain(
      "📋 Full board (44) — optional long shot — not booked · market more than 1 in 1,000,000,000,000"
    );
    expect(caption).toContain("Shortest-priced, all sources agree (4) — ABC123 · @5.10");
    expect(caption.indexOf("GHI789")).toBeLessThan(caption.indexOf("ACCA 39"));
  });

  it("booked codes come before unbooked lines even when the input order differs", () => {
    const shuffled = [slips[3], slips[0], slips[4], slips[1]] as CaptionSlip[];
    const lines = formatDeliveryCaption({ ...base, slips: shuffled }).split("\n");
    const at = (n: string): number => lines.findIndex((l) => l.includes(n));
    expect(at("ABC123")).toBeLessThan(at("DEF456") + 5);
    expect(Math.max(at("ABC123"), at("DEF456"))).toBeLessThan(
      Math.min(at("ACCA 39"), at("Full board"))
    );
  });

  it("a booked long shot (env on) prints its code like any other slip", () => {
    const booked: CaptionSlip = {
      ...(slips[3] as CaptionSlip),
      code: "JKL012",
      combinedOdds: 912.5,
    };
    const caption = formatDeliveryCaption({ ...base, slips: [booked] });
    expect(caption).toContain("ACCA 39 (31) — JKL012 · @912.50");
    expect(caption).not.toContain("optional long shot");
  });

  it("formatOneIn is deterministic and refuses unusable chances", () => {
    expect(formatOneIn(0.2)).toBe("1 in 5.0");
    expect(formatOneIn(1 / 1234567)).toBe("1 in 1,234,567");
    expect(formatOneIn(0)).toBeNull();
    expect(formatOneIn(null)).toBeNull();
    expect(formatOneIn(Number.NaN)).toBeNull();
  });
});
