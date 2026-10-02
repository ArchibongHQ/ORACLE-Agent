/** [2026-10-02 — ORACLE overhaul B1/B3/B4] The four booking codes and the
 *  delivery caption.
 *
 *  What these tests exist to prevent:
 *   - the delivered ticket list drifting away from "exactly four" (it was eight
 *     on 2026-10-02: 3 singles + 2 builders + full board + goals + DC);
 *   - a code reaching the HTML but not the Telegram caption — the 2026-10-02
 *     caption carried NO codes at all, which is R3's exact defect;
 *   - a slip padded to a fixed size instead of omitted with a reason;
 *   - a caption over Telegram's 1024-character limit on a fat day.
 */
import { describe, expect, it } from "vitest";
import {
  ACCA_MAX_PER_LEAGUE_FAMILY,
  ACCA_MIN_EV,
  ACCA_MIN_ODDS,
  type BookingCode,
  BOOKING_CODE_MAX_LEGS,
  buildBookingCodes,
  buildSlipPolicy,
  DC_ONLY_INCLUDES_SECOND_HALF,
  selectAccaLegs,
  type SlipRow,
} from "../src/slipPolicy.js";
import {
  CAPTION_MAX_CHARS,
  formatCaptionDate,
  formatDeliveryCaption,
  formatNoBetCaption,
} from "../src/deliveryCaption.js";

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

describe("B1 — exactly four booking codes", () => {
  it("a healthy board produces exactly the four R2 kinds, in order", () => {
    const rows = [
      row({ marketType: "over25" }),
      row({ marketType: "team_home_over05" }),
      row({ marketType: "dc_1x", odds: 1.4, bookOdds: 1.4, evShip: 0.05 }),
      row({ marketType: "dc_12", odds: 1.4, bookOdds: 1.4, evShip: 0.04 }),
      row({ marketType: "dc_x2", odds: 1.4, bookOdds: 1.4, evShip: 0.03 }),
      row({ marketType: "ah_home_minus05", odds: 1.9, bookOdds: 1.9, evShip: 0.09 }),
      row({ marketType: "over15", bookOdds: 1.5, evShip: 0.06 }),
      row({ marketType: "over35", bookOdds: 3.2, evShip: 0.05 }),
    ];
    const codes = buildBookingCodes(rows);
    expect(codes.map((c) => c.kind)).toEqual([
      "full-board",
      "goals-only",
      "dc-only",
      "acca-builder",
    ]);
  });

  it("the full-board code carries every bookable row and caps at 39", () => {
    const rows = Array.from({ length: 60 }, () => row());
    const full = buildBookingCodes(rows).find((c) => c.kind === "full-board")!;
    expect(full.legs).toHaveLength(BOOKING_CODE_MAX_LEGS);
    expect(full.label).toBe(`Full Board (${BOOKING_CODE_MAX_LEGS})`);
  });

  it("carries the model hit probability, the fair one and the MULTIPLICATIVE EV", () => {
    const codes = buildBookingCodes([
      row({ pShip: 0.8, marketFair: 0.7, bookOdds: 2, evShip: 0.6 }),
      row({ pShip: 0.5, marketFair: 0.45, bookOdds: 3, evShip: 0.5 }),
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

describe("B3 — the caption carries the four codes (R3)", () => {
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
    expect(caption).toContain("9 value · 4 banker · 1 AH-pivot");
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

describe("B4 — the NO-BET day", () => {
  it("is a stated, successful delivery — not a failure and not an empty report", () => {
    const caption = formatNoBetCaption({
      date: "2026-10-02",
      fixturesConsidered: 224,
      nearMisses: 10,
    });
    expect(caption).toContain("NO BET today");
    expect(caption).toContain("0 cleared the bars");
    expect(caption).toContain("224");
    expect(caption).toContain("10 near-misses inside");
  });
});
