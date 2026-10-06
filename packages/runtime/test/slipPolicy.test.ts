/** [2026-10-02 — ORACLE overhaul B1/B3/B4] The six booking codes and the
 *  delivery caption (four R2 codes + Supported §4.3a + Lean Phase 6).
 *
 *  What these tests exist to prevent:
 *   - the delivered ticket list drifting away from "exactly six" (it was eight
 *     on 2026-10-02: 3 singles + 2 builders + full board + goals + DC);
 *   - a code reaching the HTML but not the Telegram caption — the 2026-10-02
 *     caption carried NO codes at all, which is R3's exact defect;
 *   - a slip padded to a fixed size instead of omitted with a reason;
 *   - a caption over Telegram's 1024-character limit on a fat day.
 */
import { describe, expect, it } from "vitest";
import {
  CAPTION_MAX_CHARS,
  formatCaptionDate,
  formatDeliveryCaption,
  formatNoBetCaption,
} from "../src/deliveryCaption.js";
import {
  ACCA_MAX_PER_LEAGUE_FAMILY,
  ACCA_MIN_EV,
  ACCA_MIN_ODDS,
  BOOKING_CODE_MAX_LEGS,
  type BookingCode,
  buildBookingCodes,
  buildSlipPolicy,
  DC_ONLY_INCLUDES_SECOND_HALF,
  directionOf,
  isLeanRow,
  isPushCapableMarketType,
  LEAN_MIN_EV,
  pushProbOf,
  type SlipRow,
  selectAccaLegs,
} from "../src/slipPolicy.js";

let seq = 0;
/** Default rows sit in their OWN league family, which is the realistic case: the
 *  ACCA Builder's 2-per-family cap would otherwise starve every multi-league
 *  test to 2 legs. Tests that exercise the cap set `leagueFamily` explicitly. */
const row = (over: Partial<SlipRow> = {}): SlipRow => {
  seq += 1;
  return {
    home: `Home ${seq}`,
    away: `Away ${seq}`,
    league: `League ${seq}`,
    leagueFamily: `FAM-${seq}`,
    kickoffUtc: "2026-10-02T20:00:00Z",
    market: "Over 2.5 Goals",
    marketType: "over25",
    bookOdds: 2.1,
    modelProb: 0.6,
    marketFair: 0.47,
    pShip: 0.58,
    evShip: 0.218,
    edge: 0.11,
    track: "value",
    corroborationCount: 3,
    stakePct: 1,
    ...over,
  };
};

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
// A misclassification silently disables or misapplies the cap.
describe("Phase 6 — directionOf", () => {
  it("classifies every documented direction", () => {
    const T: [string, string][] = [
      // DC is a direction of its own, NOT folded into home/away
      ["dc_1x", "side"],
      ["dc_12", "side"],
      ["dc_x2", "side"],
      ["sh_dc_12", "side"],
      ["htft_home_home", "side"],
      ["dnb_home", "home"],
      ["dnb_away", "away"],
      ["ah_home_minus1", "home"],
      ["ah_away_minus1", "away"],
      ["gb_home_1_3", "home"],
      ["gb_away_1_3", "away"],
      ["home_either_half", "home"],
      ["away_either_half", "away"],
      ["home_to_qualify", "home"],
      ["away_to_qualify", "away"],
      ["home_or_over25", "over"],
      ["away_or_over25", "over"],
      ["home_or_under25", "under"],
      ["away_or_under25", "under"],
      ["btts_yes", "over"],
      ["btts_no", "under"],
      ["over25", "over"],
      ["under25", "under"],
      ["fh_over15", "over"],
      ["sh_over25", "over"],
      ["team_home_over15", "over"],
      ["team_away_over15", "over"],
      ["corners_over_9_5", "over"],
      ["shots_over_4_5", "over"],
      // DC∧Over combos: FIRST MATCH WINS, so the DC rule above catches them and
      // they count as `side`. A dead `and_over25 -> "over"` branch used to sit
      // at the bottom of the classifier claiming the opposite; it was
      // unreachable. `side` is kept (it is the documented DC policy and what
      // the golden board already did) and the alternative is flagged in the
      // source rather than decided here.
      ["dc1x_and_over25", "side"],
      ["dc12_and_over25", "side"],
      // a lone draw backs neither side
      ["draw", "none"],
      ["x", "none"],
      // unrecognised never guesses
      ["totally_unknown", "none"],
    ];
    for (const [mt, want] of T) expect(directionOf({ marketType: mt }), mt).toBe(want);
  });

  it("falls back to the LABEL only when there is no marketType", () => {
    expect(directionOf({ market: "Over 2.5 Goals" })).toBe("over");
    expect(directionOf({ market: "Under 2.5 Goals" })).toBe("under");
    expect(directionOf({ market: "Home" })).toBe("home");
    expect(directionOf({ market: "Some Unknown Prop" })).toBe("none");
    // and marketType WINS when both are present (the DC-labelled-Over fixture)
    expect(directionOf({ marketType: "dc_1x", market: "Over 2.5 Goals" })).toBe("side");
  });
});

// ── [Phase 6] the lean band boundaries ───────────────────────────────────────
// The band is `LEAN_MIN_EV ≤ EV < 0`. The existing test used -0.008 (in) and
// -0.02 (out), so NEITHER edge was pinned.
describe("Phase 6 — the lean band edges", () => {
  const mk = (evShip: number): SlipRow => row({ evShip, bookOdds: 1.9 });

  it("pins both edges: inclusive low, exclusive high", () => {
    expect(isLeanRow(mk(LEAN_MIN_EV))).toBe(true); // inclusive lower edge
    expect(isLeanRow(mk(LEAN_MIN_EV - 1e-9))).toBe(false); // one ulp below
    expect(isLeanRow(mk(LEAN_MIN_EV - 0.001))).toBe(false);
    expect(isLeanRow(mk(-1e-9))).toBe(true); // just below zero is IN
    expect(isLeanRow(mk(0))).toBe(false); // exactly zero is a money row
    expect(isLeanRow(mk(0.05))).toBe(false);
  });

  it("requires C >= 2: a near miss backed by one source is a guess", () => {
    expect(isLeanRow(mk(-0.01))).toBe(true); // default row has C = 3
    expect(isLeanRow({ ...mk(-0.01), corroborationCount: 2 })).toBe(true);
    expect(isLeanRow({ ...mk(-0.01), corroborationCount: 1 })).toBe(false);
    expect(isLeanRow({ ...mk(-0.01), corroborationCount: null })).toBe(false);
  });

  it("the Supported tier owns the 5th code and never doubles as lean", () => {
    const sup: SlipRow = { ...mk(-0.01), track: "supported", stakePct: 0 };
    expect(isLeanRow(sup)).toBe(false);
  });
});

describe("B1 — exactly six booking codes", () => {
  it("a healthy board produces exactly the six kinds, in order", () => {
    const rows = [
      row({ marketType: "over25" }),
      row({ marketType: "team_home_over05" }),
      row({ marketType: "dc_1x", odds: 1.4, bookOdds: 1.4, evShip: 0.05 }),
      row({ marketType: "dc_12", odds: 1.4, bookOdds: 1.4, evShip: 0.04 }),
      row({ marketType: "dc_x2", odds: 1.4, bookOdds: 1.4, evShip: 0.03 }),
      row({ marketType: "ah_home_minus05", odds: 1.9, bookOdds: 1.9, evShip: 0.09 }),
      row({ marketType: "over15", bookOdds: 1.5, evShip: 0.06 }),
      row({ marketType: "over35", bookOdds: 3.2, evShip: 0.05 }),
      // Supported + lean rows so the 5th and 6th codes build too.
      row({ track: "supported", stakePct: 0, marketType: "dc_1x", bookOdds: 1.4, evShip: -0.02 }),
      row({ marketType: "ah_away_minus05", bookOdds: 1.9, evShip: -0.005 }),
      row({ marketType: "dnb_away", bookOdds: 1.8, evShip: -0.008 }),
      row({ marketType: "over15", bookOdds: 1.5, evShip: -0.01 }),
    ];
    const codes = buildBookingCodes(rows);
    expect(codes.map((c) => c.kind)).toEqual([
      "full-board",
      "goals-only",
      "dc-only",
      "acca-builder",
      "supported",
      "lean",
    ]);
  });

  it("the full-board code carries every bookable row and caps at 39", () => {
    // Direction-mixed so the 39-leg ceiling is what binds, not the 60%
    // concentration cap: 60 rows cycling over/home/away/side.
    const mts = ["over25", "ah_home_minus05", "ah_away_minus05", "dc_1x"];
    const rows = Array.from({ length: 60 }, (_, i) => row({ marketType: mts[i % mts.length]! }));
    const full = buildBookingCodes(rows).find((c) => c.kind === "full-board")!;
    expect(full.legs).toHaveLength(BOOKING_CODE_MAX_LEGS);
    expect(full.label).toBe(`Full Board (${BOOKING_CODE_MAX_LEGS})`);
  });

  it("carries the model hit probability, the fair one and the MULTIPLICATIVE EV", () => {
    // Mixed directions (over + away) so the concentration cap does not trim:
    // two legs, neither direction over 60%.
    const codes = buildBookingCodes([
      row({ pShip: 0.8, marketFair: 0.7, bookOdds: 2, evShip: 0.6 }),
      row({
        marketType: "ah_away_minus05",
        pShip: 0.5,
        marketFair: 0.45,
        bookOdds: 3,
        evShip: 0.5,
      }),
    ]);
    const full = codes.find((c) => c.kind === "full-board")!;
    expect(full.hitProbModel).toBeCloseTo(0.4, 10);
    expect(full.hitProbFair).toBeCloseTo(0.315, 10);
    // 0.8*2 * 0.5*3 - 1 = 2.4 - 1 = 1.4 — NOT the sum of leg EVs (0.6 + 0.5).
    expect(full.evModel).toBeCloseTo(1.4, 10);
  });

  it("hitProbFair is null when any leg lacks a fair price (never invented)", () => {
    const codes = buildBookingCodes([row(), row({ marketFair: null })]);
    expect(codes.find((c) => c.kind === "full-board")!.hitProbFair).toBeNull();
  });

  it("OD-2: 2H-DC legs ride the full board but NOT the DC-Only code", () => {
    expect(DC_ONLY_INCLUDES_SECOND_HALF).toBe(false);
    const codes = buildBookingCodes([
      row({ marketType: "sh_dc_1x", odds: 1.4, bookOdds: 1.4, evShip: 0.05 }),
    ]);
    const dc = codes.find((c) => c.kind === "dc-only");
    expect(dc).toBeUndefined();
    const full = codes.find((c) => c.kind === "full-board")!;
    expect(full.legs.map((l) => l.marketType)).toEqual(["sh_dc_1x"]);
  });

  it("never books an Under, a tail-guarded row, a played row or a late row", () => {
    const codes = buildBookingCodes([
      row({ market: "Under 2.5 Goals", marketType: "under25" }),
      row({ tailGuarded: true }),
      row({ stillToPlay: false }),
      row({ lateSingleOnly: true }),
      row(),
    ]);
    const legs = codes.find((c) => c.kind === "full-board")!.legs;
    expect(legs).toHaveLength(1);
    expect(legs[0]!.market).toBe("Over 2.5 Goals");
  });

  it("still throws on an unmapped market family — never skip silently", () => {
    expect(() => buildBookingCodes([row({ marketType: "brand_new_family" })])).toThrow(
      /match no booking-code bucket/
    );
  });
});

describe("B1 — the ACCA Builder", () => {
  const accaRows = (n: number, over: Partial<SlipRow> = {}): SlipRow[] =>
    Array.from({ length: n }, (_, i) =>
      row({ bookOdds: 1.8 + i * 0.1, evShip: 0.1 - i * 0.005, ...over })
    );

  it("takes the 5 highest-EV legs (OD-3: EV desc, edge tie-break)", () => {
    const legs = selectAccaLegs(accaRows(9));
    expect(legs).toHaveLength(5);
    // accaRows gives row i odds 1.8+0.1i and evShip 0.10-0.005i, so the five
    // highest EV are exactly i = 0..4.
    expect(legs.map((l) => Number(l.odds.toFixed(6)))).toEqual([1.8, 1.9, 2, 2.1, 2.2]);
  });

  it("respects its own floors: >= +2% EV and >= 1.20 odds", () => {
    expect(ACCA_MIN_EV).toBe(0.02);
    expect(ACCA_MIN_ODDS).toBe(1.2);
    const legs = selectAccaLegs([
      ...accaRows(4),
      row({ bookOdds: 1.18, evShip: 0.3 }), // below the odds floor
      row({ bookOdds: 2.0, evShip: 0.015 }), // below the EV floor
    ]);
    expect(legs.every((l) => l.odds >= ACCA_MIN_ODDS)).toBe(true);
    expect(legs).toHaveLength(4);
  });

  it("never takes two legs from the same fixture", () => {
    const legs = selectAccaLegs([
      row({ home: "A", away: "B", bookOdds: 1.9, evShip: 0.1 }),
      row({ home: "A", away: "B", marketType: "dc_1x", bookOdds: 1.5, evShip: 0.09 }),
      row({ home: "C", away: "D", bookOdds: 1.8, evShip: 0.08 }),
      row({ home: "E", away: "F", bookOdds: 1.7, evShip: 0.07 }),
      row({ home: "G", away: "H", bookOdds: 1.6, evShot: 0.06, evShip: 0.06 }),
    ]);
    const fixtures = legs.map((l) => l.fixture);
    expect(new Set(fixtures).size).toBe(fixtures.length);
  });

  it("caps at 2 legs per league family", () => {
    expect(ACCA_MAX_PER_LEAGUE_FAMILY).toBe(2);
    const legs = selectAccaLegs([
      row({ leagueFamily: "A", bookOdds: 2.0, evShip: 0.1 }),
      row({ leagueFamily: "A", bookOdds: 1.9, evShip: 0.09 }),
      row({ leagueFamily: "A", bookOdds: 1.8, evShip: 0.08 }),
      row({ leagueFamily: "B", bookOdds: 1.7, evShip: 0.07 }),
      row({ leagueFamily: "B", bookOdds: 1.6, evShip: 0.06 }),
      row({ leagueFamily: "C", bookOdds: 1.5, evShip: 0.05 }),
    ]);
    const perFamily = new Map<string, number>();
    for (const l of legs) perFamily.set(l.leagueFamily, (perFamily.get(l.leagueFamily) ?? 0) + 1);
    for (const n of perFamily.values()) expect(n).toBeLessThanOrEqual(2);
    expect(perFamily.get("A")).toBe(2);
  });

  it("OMITS the code below 3 qualifying legs — never padded to five", () => {
    const codes = buildBookingCodes([
      row({ bookOdds: 1.9, evShip: 0.05 }),
      row({ bookOdds: 1.9, evShip: 0.04 }),
    ]);
    expect(codes.map((c) => c.kind)).not.toContain("acca-builder");
    const policy = buildSlipPolicy(
      [row({ bookOdds: 1.9, evShip: 0.05 }), row({ bookOdds: 1.9, evShip: 0.04 })],
      "on"
    );
    expect(policy.omissions?.join(" ")).toMatch(/acca-builder.*omitted, not padded/);
  });

  it("excludes a leg kicking off inside the +60-minute ship window (S5)", () => {
    const now = new Date("2026-10-02T08:57:00Z");
    // Five candidates so the >=3-leg minimum is met by the SURVIVORS, not by
    // the legs the window is supposed to remove.
    const legs = selectAccaLegs(
      [
        row({ kickoffUtc: "2026-10-02T20:00:00Z", bookOdds: 1.9, evShip: 0.09 }),
        row({ kickoffUtc: "2026-10-02T09:30:00Z", bookOdds: 1.9, evShip: 0.1 }),
        row({ kickoffUtc: "2026-10-02T09:57:00Z", bookOdds: 1.9, evShip: 0.08 }),
        row({ kickoffUtc: "2026-10-02T09:56:59Z", bookOdds: 1.9, evShip: 0.07 }),
        row({ kickoffUtc: "2026-10-02T18:00:00Z", bookOdds: 1.9, evShip: 0.06 }),
        row({ kickoffUtc: "2026-10-02T17:00:00Z", bookOdds: 1.9, evShip: 0.05 }),
      ],
      { nowUtc: now }
    );
    const kos = legs.map((l) => l.kickoffUtc);
    expect(kos).not.toContain("2026-10-02T09:30:00Z");
    expect(kos).not.toContain("2026-10-02T09:56:59Z");
    expect(kos).toContain("2026-10-02T09:57:00Z"); // exactly +60 min is admissible
  });
});

describe("B3 — the caption carries the six codes (R3)", () => {
  const base = {
    date: "2026-10-02",
    picks: 14,
    maxPicks: 39,
    valueCount: 9,
    bankerCount: 4,
    pivotCount: 1,
  };
  const fourCodes: Array<{
    kind: BookingCode["kind"];
    label: string;
    legs: number;
    combinedOdds: number;
    code: string;
    hitProbModel: number;
  }> = [
    {
      kind: "full-board",
      label: "Full Board (14)",
      legs: 14,
      combinedOdds: 38.4,
      code: "ABC123",
      hitProbModel: 0.02,
    },
    {
      kind: "goals-only",
      label: "Goals Only (6)",
      legs: 6,
      combinedOdds: 4.1,
      code: "DEF456",
      hitProbModel: 0.44,
    },
    {
      kind: "dc-only",
      label: "DC Only (3)",
      legs: 3,
      combinedOdds: 2.05,
      code: "GHI789",
      hitProbModel: 0.78,
    },
    {
      kind: "acca-builder",
      label: "ACCA Builder (5)",
      legs: 5,
      combinedOdds: 7.92,
      code: "JKL012",
      hitProbModel: 0.31,
    },
  ];

  it("prints every code with its odds and the ACCA hit probability", () => {
    const caption = formatDeliveryCaption({
      ...base,
      slips: fourCodes.map((s) => ({ ...s })),
      bestValue: {
        fixture: "Eldense v Oviedo",
        market: "Oviedo AH +0.5",
        odds: 1.52,
        ev: 0.068,
      },
      dataHealth: "xg 172/224 · goals 151/224",
      coverageAlerts: 0,
      yesterday: { wins: 8, losses: 3, pushes: 1, roi: 0.062 },
    });
    expect(caption).toContain("ABC123");
    expect(caption).toContain("DEF456");
    expect(caption).toContain("GHI789");
    expect(caption).toContain("JKL012");
    expect(caption).toContain("@38.40");
    expect(caption).toContain("model hit ≈ 31%");
    expect(caption).toContain("Eldense v Oviedo");
    expect(caption).toContain("EV +6.8%");
    expect(caption).toContain("xg 172/224");
    expect(caption).toContain("coverage alerts: none");
    expect(caption).toContain("8W 3L 1P · ROI +6.2%");
  });

  it("states the ceiling and the counts in the headline", () => {
    const caption = formatDeliveryCaption({ ...base, slips: [] });
    expect(caption).toContain("14 picks (max 39)");
    // "banker selection", not "banker": J1 bans the bare word as internal
    // jargon and test/captionSte.test.ts holds the caption to that.
    expect(caption).toContain("9 value · 4 banker selection · 1 AH-pivot");
  });

  it("a missing code renders 'not booked' with its reason", () => {
    const caption = formatDeliveryCaption({
      ...base,
      slips: [
        {
          kind: "acca-builder",
          label: "ACCA Builder (0)",
          legs: 0,
          code: null,
          reason: "only 2 legs qualified",
        },
      ],
    });
    expect(caption).toContain("— not booked (only 2 legs qualified)");
  });

  it("stays under Telegram's 1024-char limit on a fat day with long team names", () => {
    const long = "Verein für Fußball超额 Sankt Pölten Großgespenster FC 1999";
    const caption = formatDeliveryCaption({
      ...base,
      picks: 39,
      slips: fourCodes.map((s) => ({ ...s })),
      bestValue: { fixture: `${long} v ${long}`, market: long, odds: 1.15, ev: 0.001 },
      dataHealth: "xg 172/224 · goals 151/224 · h2h 180/224",
      coverageAlerts: 3,
      yesterday: { wins: 39, losses: 39, pushes: 39, roi: -1 },
    });
    expect(caption.length).toBeLessThanOrEqual(CAPTION_MAX_CHARS);
    // The codes survive the shedding; only the optional tail goes.
    expect(caption).toContain("ABC123");
    expect(caption).toContain("JKL012");
  });

  it("states the analyst status when stamped and omits it otherwise", () => {
    expect(formatDeliveryCaption({ ...base, slips: [], analystStatus: "partial" })).toContain(
      "Analyst: partial"
    );
    expect(formatDeliveryCaption({ ...base, slips: [] })).not.toContain("Analyst:");
  });

  it("sheds the analyst line before the codes on a fat day", () => {
    const long = "Verein für Fußball超额 Sankt Pölten Großgespenster FC 1999";
    const caption = formatDeliveryCaption({
      ...base,
      picks: 39,
      slips: fourCodes.map((s) => ({ ...s })),
      bestValue: { fixture: `${long} v ${long}`, market: long, odds: 1.15, ev: 0.001 },
      dataHealth: "xg 172/224 · goals 151/224 · h2h 180/224",
      coverageAlerts: 3,
      analystStatus: "on",
      yesterday: { wins: 39, losses: 39, pushes: 39, roi: -1 },
    });
    expect(caption.length).toBeLessThanOrEqual(CAPTION_MAX_CHARS);
    expect(caption).toContain("ABC123");
  });

  it("flags a single-engine day (T2 fallback)", () => {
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

/** [2026-10-04 §4.3a] The 5th code. Earlier (P1) this gap was intentional and
 *  pinned: `BookingCodeKind` was "still the 4 codes" and `track: "supported"`
 *  could validate but not book (tools/oracle_engine/test_slate_contract.py).
 *  The owner amended R2/R3 to FIVE codes, so the pin is lifted here. */
describe("§4.3a — the Supported (5th) slip", () => {
  const sup = (over: Partial<SlipRow> = {}): SlipRow =>
    row({
      track: "supported",
      stakePct: 0,
      evShip: -0.02,
      marketFair: 0.55,
      pShip: 0.56,
      marketType: "over15",
      bookOdds: 1.7,
      ...over,
    });
  const MONEY_KINDS = ["full-board", "goals-only", "dc-only", "acca-builder"];
  const board = (): SlipRow[] => [
    row({ marketType: "over25" }),
    row({ marketType: "dc_1x", bookOdds: 1.4, evShip: 0.05 }),
    row({ marketType: "over15", bookOdds: 1.5, evShip: 0.06 }),
    row({ marketType: "over35", bookOdds: 3.2, evShip: 0.05 }),
  ];

  it("a Supported row appears ONLY in `supported`, never in the four money codes", () => {
    const s = sup({ home: "SUPHOME", away: "SUPAWAY" });
    // Second Supported leg on the AWAY side so the 60% concentration cap
    // does not trim the code: two overs of two would keep only one.
    const codes = buildBookingCodes([...board(), s, sup({ marketType: "dnb_away" })]);
    expect(codes.map((c) => c.kind)).toEqual([...MONEY_KINDS, "supported"]);
    for (const c of codes.filter((k) => MONEY_KINDS.includes(k.kind))) {
      expect(c.legs.some((l) => l.track === "supported")).toBe(false);
      expect(c.legs.some((l) => l.fixture === "SUPHOME v SUPAWAY")).toBe(false);
    }
    const supported = codes.find((c) => c.kind === "supported")!;
    expect(supported.label).toBe("Supported (2)");
    expect(supported.legs.every((l) => l.track === "supported")).toBe(true);
    expect(supported.legs.map((l) => l.fixture)).toContain("SUPHOME v SUPAWAY");
  });

  it("the four money codes are identical with or without Supported rows", () => {
    const b = board(); // one board instance: row() draws fresh fixtures on every call
    const without = buildBookingCodes(b);
    const withSup = buildBookingCodes([...b, sup(), sup()]).filter((c) =>
      MONEY_KINDS.includes(c.kind)
    );
    expect(withSup).toEqual(without);
  });

  it("recognises the tier via `tier: 'supported'` as well as `track`", () => {
    const codes = buildBookingCodes([...board(), sup({ track: "value", tier: "supported" })]);
    expect(
      codes.find((c) => c.kind === "full-board")!.legs.some((l) => l.track === "supported")
    ).toBe(false);
    expect(codes.find((c) => c.kind === "supported")!.legs).toHaveLength(1);
  });

  it("X' > 0 rows are excluded (X' = 0 / absent qualify)", () => {
    const codes = buildBookingCodes([
      ...board(),
      sup({ x: 1 }),
      sup({ x: 3 }),
      sup({ x: 0, home: "OK0", away: "ZERO" }),
      // Away side, so the two qualifying legs do not trip the 60% cap on
      // a two-leg code (two overs of two would keep only one).
      sup({ x: null, home: "OK1", away: "NULL", marketType: "dnb_away" }),
    ]);
    const s = codes.find((c) => c.kind === "supported")!;
    expect(s.legs.map((l) => l.fixture).sort()).toEqual(["OK0 v ZERO", "OK1 v NULL"]);
  });

  it("is omitted with a stated reason when there are no bookable Supported legs — never padded", () => {
    const rows = [
      ...board(),
      sup({ x: 2 }),
      sup({ stillToPlay: false }),
      sup({ tailGuarded: true }),
    ];
    const codes = buildBookingCodes(rows);
    expect(codes.map((c) => c.kind)).not.toContain("supported");
    const policy = buildSlipPolicy(rows, "on");
    expect(policy.omissions?.join(" ")).toMatch(/supported:.*omitted, not padded/);
    // A board with no Supported rows at all says the same.
    expect(buildSlipPolicy(board(), "on").omissions?.join(" ")).toMatch(/supported:/);
  });

  it("one Supported leg per fixture", () => {
    const codes = buildBookingCodes([
      ...board(),
      sup({ home: "A", away: "B" }),
      sup({ home: "A", away: "B", marketType: "dc_1x" }),
    ]);
    expect(codes.find((c) => c.kind === "supported")!.legs).toHaveLength(1);
  });

  it("combined Value + Banker + Supported <= 39, and Value/Banker take precedence", () => {
    // Direction-mixed so the 39-leg ceiling binds, not the concentration cap.
    const mts = ["over25", "ah_home_minus05", "ah_away_minus05", "dc_1x"];
    const supMts = ["over15", "dnb_home", "dnb_away", "dc_1x"];
    // 30 money rows + 10 Supported -> 30 money ship, 9 Supported fit.
    const money = Array.from({ length: 30 }, (_, i) => row({ marketType: mts[i % mts.length]! }));
    const supp = Array.from({ length: 10 }, (_, i) =>
      sup({ marketType: supMts[i % supMts.length]! })
    );
    const codes = buildBookingCodes([...supp, ...money]); // Supported listed FIRST on purpose
    const full = codes.find((c) => c.kind === "full-board")!;
    const s = codes.find((c) => c.kind === "supported")!;
    expect(full.legs).toHaveLength(30); // no money row was displaced
    expect(full.legs.length + s.legs.length).toBeLessThanOrEqual(BOOKING_CODE_MAX_LEGS);
    // EXACT, not `> 0`. The ceiling arithmetic is the thing under test: 39 − 30
    // = 9, and the Phase 6 cap pass trimmed this assertion to `> 0` when the
    // lean code landed, which let the head-room computation (and the
    // `moneyBoard.length` vs `bookableRows.length` question behind it) drift
    // without a single failure.
    expect(s.legs).toHaveLength(BOOKING_CODE_MAX_LEGS - 30);
  });

  it("a full 39-row money board leaves NO room: Supported is omitted", () => {
    const mts = ["over25", "ah_home_minus05", "ah_away_minus05", "dc_1x"];
    const money = Array.from({ length: 45 }, (_, i) => row({ marketType: mts[i % mts.length]! }));
    const codes = buildBookingCodes([...money, sup(), sup()]);
    expect(codes.map((c) => c.kind)).not.toContain("supported");
    expect(codes.find((c) => c.kind === "full-board")!.legs).toHaveLength(BOOKING_CODE_MAX_LEGS);
  });

  it("a Supported-only board still builds the `supported` code and states the money omissions", () => {
    const policy = buildSlipPolicy(
      [sup({ marketType: "over15" }), sup({ marketType: "dnb_away" })],
      "on"
    );
    expect(policy.codes.map((c) => c.kind)).toEqual(["supported"]);
    expect(policy.omissions?.join(" ")).toMatch(/full-board: no bookable rows/);
    expect(policy.legs).toHaveLength(2);
  });

  it("never books an Under or a late row on the Supported slip either", () => {
    const codes = buildBookingCodes([
      ...board(),
      sup({ market: "Under 2.5 Goals", marketType: "under25" }),
      sup({ lateSingleOnly: true }),
    ]);
    expect(codes.map((c) => c.kind)).not.toContain("supported");
  });

  it("five codes in the caption stay <= 1024 chars on a fat day, codes never dropped", () => {
    const long = "Verein für Fußball超额 Sankt Pölten Großgespenster FC 1999";
    const slips = [
      ["full-board", "Full Board (36)", "AAA111"],
      ["goals-only", "Goals Only (12)", "BBB222"],
      ["dc-only", "DC Only (1X/12/X2) (6)", "CCC333"],
      ["acca-builder", "ACCA Builder (5)", "DDD444"],
      ["supported", "Supported (3)", "EEE555"],
    ].map(([kind, label, code]) => ({
      kind: kind as BookingCode["kind"],
      label: label as string,
      legs: 3,
      combinedOdds: 12345.67,
      code: code as string,
      hitProbModel: 0.31,
    }));
    const caption = formatDeliveryCaption({
      date: "2026-10-04",
      picks: 39,
      valueCount: 30,
      bankerCount: 6,
      pivotCount: 3,
      slips,
      bestValue: { fixture: `${long} v ${long}`, market: long, odds: 1.15, ev: 0.001 },
      dataHealth: "xg 172/224 · goals 151/224 · h2h 180/224",
      coverageAlerts: 3,
      yesterday: { wins: 39, losses: 39, pushes: 39, roi: -1 },
    });
    expect(caption.length).toBeLessThanOrEqual(CAPTION_MAX_CHARS);
    for (const code of ["AAA111", "BBB222", "CCC333", "DDD444", "EEE555"]) {
      expect(caption).toContain(code);
    }
    expect(caption).toContain("Supported (3) — EEE555");
  });

  it("an omitted Supported slip prints its reason in the caption", () => {
    const caption = formatDeliveryCaption({
      date: "2026-10-04",
      picks: 4,
      valueCount: 4,
      bankerCount: 0,
      pivotCount: 0,
      slips: [
        {
          kind: "supported",
          label: "Supported",
          legs: 0,
          code: null,
          reason: "none",
          omitted: "no bookable Supported legs",
        },
      ],
    });
    expect(caption).toContain("Supported — not offered today (no bookable Supported legs)");
  });
});

describe("Phase 6 — the concentration cap (60% one-direction per code)", () => {
  it("trims an over-concentrated code lowest-EV first, with a stated reason", () => {
    // 5 overs: cap floor(5 × 0.6) = 3, so the 2 cheapest overs go. The drop
    // order reads `modelProb × odds − 1` off the LEG (SlipLeg carries no
    // evShip), so the ladder is built through modelProb, not evShip.
    const ps = [0.9, 0.8, 0.7, 0.6, 0.5];
    const rows = ps.map((p) => row({ modelProb: p, pShip: p }));
    const codes = buildBookingCodes(rows);
    const full = codes.find((c) => c.kind === "full-board")!;
    expect(full.legs).toHaveLength(3);
    expect(full.legs.map((l) => l.fixture)).toEqual(
      rows.slice(0, 3).map((r) => `${r.home} v ${r.away}`)
    );
    expect(full.dropped).toHaveLength(2);
    expect(full.dropped!.every((d) => /concentration cap/.test(d.reason))).toBe(true);
    expect(full.dropped!.some((d) => /\(EV 5\.00%\)/.test(d.reason))).toBe(true);
    expect(full.label).toBe("Full Board (3)"); // the label states the TRIMMED count
  });

  it("a direction-mixed code is untouched", () => {
    const codes = buildBookingCodes([
      row({ marketType: "over25" }),
      row({ marketType: "ah_home_minus05" }),
      row({ marketType: "ah_away_minus05" }),
      row({ marketType: "dc_1x" }),
    ]);
    const full = codes.find((c) => c.kind === "full-board")!;
    expect(full.legs).toHaveLength(4);
    expect(full.dropped ?? []).toHaveLength(0);
  });

  it("a one-leg code never vanishes (the floor of 1)", () => {
    const codes = buildBookingCodes([row({ marketType: "dc_1x", evShip: 0.05 })]);
    const dc = codes.find((c) => c.kind === "dc-only")!;
    expect(dc.legs).toHaveLength(1);
  });
});

describe("Phase 6 — the lean (6th) code: near-zero-EV watchlist at 0% stake", () => {
  // EV in [−1.5%, 0), C ≥ 2, at least 3 legs — else omitted, never padded.
  const leanRow = (over: Partial<SlipRow> = {}) => row({ evShip: -0.008, bookOdds: 1.9, ...over });

  it("builds from qualifying rows at zero stake", () => {
    const codes = buildBookingCodes([
      leanRow({ marketType: "over25" }),
      leanRow({ marketType: "ah_home_minus05" }),
      leanRow({ marketType: "ah_away_minus05" }),
      row({ marketType: "dc_1x", evShip: 0.05 }),
    ]);
    const lean = codes.find((c) => c.kind === "lean")!;
    expect(lean.legs).toHaveLength(3);
    expect(lean.legs.every((l) => l.stakePct === 0)).toBe(true);
    expect(lean.label).toMatch(/0% stake/);
  });

  it("is omitted below 3 qualifying legs, with a stated reason", () => {
    const rows = [leanRow({ marketType: "over25" }), leanRow({ marketType: "dc_1x" })];
    const codes = buildBookingCodes(rows);
    expect(codes.map((c) => c.kind)).not.toContain("lean");
    const policy = buildSlipPolicy(rows, "on");
    expect(policy.omissions?.join(" ")).toMatch(/lean:.*omitted, not padded/);
  });

  it("rejects rows below −1.5% EV or with C < 2", () => {
    const codes = buildBookingCodes([
      leanRow({ marketType: "over25" }),
      leanRow({ marketType: "ah_home_minus05" }),
      leanRow({ marketType: "ah_away_minus05" }),
      leanRow({ marketType: "dc_1x", evShip: -0.02 }), // too negative: −2%
      leanRow({ marketType: "dc_12", corroborationCount: 1 }), // too thin: C = 1
    ]);
    const lean = codes.find((c) => c.kind === "lean")!;
    expect(lean.legs).toHaveLength(3);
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
