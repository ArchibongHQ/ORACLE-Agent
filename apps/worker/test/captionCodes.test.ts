/** [2026-10-02 — ORACLE overhaul B3; rewritten 2026-10-11 W5b for the five method slips]
 *  Merging booked codes into the caption.
 *
 *  The pipeline builds the caption BEFORE booking runs, so every slip line reads
 *  "— not booked". Booking then writes `.tmp/booking_{date}.json`. These tests
 *  cover the substitution and, more importantly, the failure modes: a missing or
 *  malformed artifact must leave the caption intact rather than dropping codes.
 *
 *  Replaced vs the pre-W5b file: the six old kinds (full-board, goals-only, dc-only,
 *  acca-builder, supported, lean) and their emoji are retired; the same behaviours
 *  are asserted on BANKERS / GOALS / GOALRICH / ACCA39 / FULL.
 */
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  bookingCodeCensus,
  CAPTION_MAX_CHARS,
  fitCodesUnderCap,
  plainReason,
  readBookingCodeCensus,
  SLIP_LINE_MAX_CHARS,
  slipKindLines,
  withBookingCodes,
  withSlipKindNotes,
} from "../src/captionCodes.js";

let root: string;
const CAPTION = [
  "ORACLE · Fri 2 Oct 2026 · 14 picks (max 39) · 9 value · 4 banker selection · 1 AH-pivot",
  "🏦 Shortest-priced, all sources agree (5) — not booked (not booked yet)",
  "⚽ Goals (6) — not booked (not booked yet)",
  "🔥 Goal-rich (3) — not booked (not booked yet)",
  "🎟 ACCA 39 (14) — not booked (not booked yet)",
  "📋 Full board (14) — not booked (not booked yet)",
  "Verifier: ALL CHECKS PASS",
  "⭐ Best value: Eldense v Oviedo — Oviedo AH +0.5 @1.52 (EV +6.8%)",
  "Data: xg 172/224 · goals 151/224 · ⚠ coverage alerts: none",
].join("\n");

const writeBooking = (payload: unknown): void => {
  const dir = join(root, ".tmp");
  mkdirSync(dir, { recursive: true });
  writeFileSync(join(dir, "booking_2026-10-02.json"), JSON.stringify(payload), "utf8");
};

beforeEach(() => {
  root = join(
    process.cwd(),
    `.tmp-test-caption-${Date.now()}-${Math.random().toString(36).slice(2)}`
  );
});
afterEach(() => {
  rmSync(root, { recursive: true, force: true });
});

describe("withBookingCodes", () => {
  it("falls back to the printed slip names when the ticket labels would push the caption past 1024 characters", () => {
    const pad = "x".repeat(120);
    const caption = [
      "ORACLE · Fri 2 Oct 2026",
      "⚽ Goals (6) — not booked (not booked yet)",
      "Verifier: Sonnet review on",
      pad,
      pad,
      pad,
      pad,
      pad,
      pad,
      pad,
      "z".repeat(60),
    ].join("\n");
    writeBooking({
      tickets: [
        {
          kind: "GOALS",
          label: `Goals (6) (Full) ${"L".repeat(200)}`,
          code: "DEF456",
          totalOdds: 4.1,
          liveUnverified: [],
        },
      ],
    });
    const out = withBookingCodes(caption, "2026-10-02", root);
    expect(out).toContain("Verifier: Sonnet review on");
    expect(out).not.toContain("L".repeat(50));
    expect(out).toContain("DEF456");
  });

  it("flags a slip that carries LIVE_UNVERIFIED legs (booked at the stale price)", () => {
    writeBooking({
      tickets: [
        {
          kind: "GOALS",
          label: "Goals (6)",
          code: "DEF456",
          totalOdds: 4.1,
          liveUnverified: [{}, {}],
        },
        {
          kind: "FULL",
          label: "Full board (14)",
          code: "JKL012",
          totalOdds: 9.3,
          liveUnverified: [],
        },
      ],
    });
    const out = withBookingCodes(CAPTION, "2026-10-02", root).split("\n");
    expect(out.find((l) => l.includes("DEF456"))).toContain("⚠ 2 leg(s) LIVE_UNVERIFIED");
    expect(out.find((l) => l.includes("JKL012"))).not.toContain("LIVE_UNVERIFIED");
  });

  it("substitutes all five booked codes with their odds", () => {
    writeBooking({
      tickets: [
        {
          kind: "BANKERS",
          label: "Shortest-priced, all sources agree (5)",
          code: "ABC123",
          totalOdds: 5.1,
        },
        { kind: "GOALS", label: "Goals (6)", code: "DEF456", totalOdds: 4.1 },
        { kind: "GOALRICH", label: "Goal-rich (3)", code: "GHI789", totalOdds: 2.05 },
        {
          kind: "ACCA39",
          label: "ACCA 39 (14)",
          code: "JKL012",
          totalOdds: 912.5,
          hitProbModel: 0.31,
        },
        { kind: "FULL", label: "Full board (14)", code: "MNO345", totalOdds: 38.4 },
      ],
    });
    const out = withBookingCodes(CAPTION, "2026-10-02", root);
    expect(out).toContain("🏦 Shortest-priced, all sources agree (5) — ABC123 · @5.10");
    expect(out).toContain("⚽ Goals (6) — DEF456 · @4.10");
    expect(out).toContain("🔥 Goal-rich (3) — GHI789 · @2.05");
    expect(out).toContain("🎟 ACCA 39 (14) — JKL012 · @912.50 · model hit ≈ 31%");
    expect(out).toContain("📋 Full board (14) — MNO345 · @38.40");
    // Non-slip lines are untouched, including the verifier line.
    expect(out).toContain("Verifier: ALL CHECKS PASS");
    expect(out).toContain("⭐ Best value: Eldense v Oviedo");
    expect(out).toContain("Data: xg 172/224");
    expect(out.length).toBeLessThanOrEqual(1024);
  });

  it("shows the BOOKED leg count when refill/re-price changed it since the caption was built", () => {
    writeBooking({
      tickets: [{ kind: "FULL", label: "Full board (11)", code: "MNO345", totalOdds: 20 }],
    });
    const out = withBookingCodes(CAPTION, "2026-10-02", root);
    expect(out).toContain("📋 Full board (11) — MNO345 · @20.00");
    expect(out).not.toContain("Full board (14)");
  });

  it("keeps an unbooked ticket 'not booked' with the booking step's reason", () => {
    writeBooking({
      tickets: [
        {
          kind: "BANKERS",
          label: "Shortest-priced, all sources agree (5)",
          code: "ABC123",
          totalOdds: 5.1,
        },
        {
          kind: "GOALRICH",
          label: "Goal-rich (3)",
          code: null,
          error: "2 leg(s) on banned events — never booked",
        },
      ],
    });
    const out = withBookingCodes(CAPTION, "2026-10-02", root);
    expect(out).toContain(
      "🔥 Goal-rich (3) — not booked (2 leg(s) on banned events — never booked)"
    );
    expect(out).toContain("Shortest-priced, all sources agree (5) — ABC123");
  });

  it("reports 0-of-N matched when a ticket has no stated error", () => {
    writeBooking({
      tickets: [{ kind: "ACCA39", label: "ACCA 39 (14)", code: null, booked: 0, unmatched: 14 }],
    });
    const out = withBookingCodes(CAPTION, "2026-10-02", root);
    expect(out).toContain("ACCA 39 (14) — not booked (0 of 14 legs matched)");
  });

  it("a ticket with only a label (no kind) still matches by slip name", () => {
    writeBooking({ tickets: [{ label: "Goals (6)", code: "DEF456", totalOdds: 4.1 }] });
    expect(withBookingCodes(CAPTION, "2026-10-02", root)).toContain("Goals (6) — DEF456 · @4.10");
  });

  it("returns the caption untouched when the artifact is missing", () => {
    expect(withBookingCodes(CAPTION, "2026-10-02", join(root, "nope"))).toBe(CAPTION);
  });

  it("returns the caption untouched when the artifact is malformed", () => {
    mkdirSync(join(root, ".tmp"), { recursive: true });
    writeFileSync(join(root, ".tmp", "booking_2026-10-02.json"), "{not json", "utf8");
    expect(withBookingCodes(CAPTION, "2026-10-02", root)).toBe(CAPTION);
  });

  it("returns the caption untouched when tickets is not an array", () => {
    writeBooking({ tickets: "nope" });
    expect(withBookingCodes(CAPTION, "2026-10-02", root)).toBe(CAPTION);
  });

  it("leaves every slip line alone when the artifact has no matching slip", () => {
    writeBooking({ tickets: [{ label: "Something Else (2)", code: "ZZZ999" }] });
    expect(withBookingCodes(CAPTION, "2026-10-02", root)).toBe(CAPTION);
  });
  it("[§17.3] keeps the 'optional long shot - not booked' line for ACCA39 / FULL and still fills the booked codes", () => {
    const caption = [
      "ORACLE · Mon 12 Oct 2026 · 7 picks (max 39)",
      "🏦 Shortest-priced, all sources agree (4) — not booked (not booked yet)",
      "⚽ Goals (6) — not booked (not booked yet)",
      "🎟 ACCA 39 (31) — optional long shot — not booked · market 1 in 5,200",
      "📋 Full board (44) — optional long shot — not booked · market 1 in 90,000",
    ].join("\n");
    writeBooking({
      tickets: [
        {
          kind: "BANKERS",
          label: "Shortest-priced, all sources agree (4)",
          code: "ABC123",
          totalOdds: 5.1,
        },
        { kind: "GOALS", label: "Goals (6)", code: "DEF456", totalOdds: 12.4 },
        {
          kind: "ACCA39",
          label: "ACCA 39 (31)",
          code: null,
          optionalLongShot: true,
          error: "optional long shot - not booked",
        },
        {
          kind: "FULL",
          label: "Full board (44)",
          code: null,
          optionalLongShot: true,
          error: "optional long shot - not booked",
        },
      ],
    });
    const lines = withBookingCodes(caption, "2026-10-02", root).split("\n");
    expect(lines[1]).toBe("🏦 Shortest-priced, all sources agree (4) — ABC123 · @5.10");
    expect(lines[2]).toBe("⚽ Goals (6) — DEF456 · @12.40");
    expect(lines[3]).toBe("🎟 ACCA 39 (31) — optional long shot — not booked · market 1 in 5,200");
    expect(lines[4]).toBe(
      "📋 Full board (44) — optional long shot — not booked · market 1 in 90,000"
    );
  });

  it("[§17.3] with the long-shot env on, a booked ACCA39 ticket prints its code as before", () => {
    writeBooking({
      tickets: [{ kind: "ACCA39", label: "ACCA 39 (14)", code: "JKL012", totalOdds: 912.5 }],
    });
    expect(withBookingCodes(CAPTION, "2026-10-02", root)).toContain(
      "ACCA 39 (14) — JKL012 · @912.50"
    );
  });
});

describe("withBookingCodes: the twelve slips (METHOD_VERSION 2026-10-12.2, §18, plus CORNERS)", () => {
  const ELEVEN: Array<[string, string, number]> = [
    ["ELITE", "Elite Gate", 3],
    ["GOALS_RICH", "Goals rich", 6],
    ["OVER15", "Over 1.5", 9],
    ["AH", "Asian Handicap", 4],
    ["INSURANCE", "Insurance", 8],
    ["MORNING", "Morning kickoffs 10:00-14:00 UTC", 2],
    ["EVENING", "Evening kickoffs 14:00+ UTC", 14],
    ["LONGSHOTS", "Long shots, odds 1.60+", 5],
    ["RANDOM", "Random draw", 11],
    ["GOALS_FAV", "Goals favourites, odds under 1.20", 7],
    ["DC12", "Double Chance Home or Away", 12],
    ["CORNERS", "Corners Only", 10],
  ];
  const CAPTION11 = [
    "ORACLE · Mon 12 Oct 2026 · 14 picks (max 39) · 9 value · 4 banker selection",
    ...ELEVEN.map(([, name, n]) => `• ${name} (${n}) — not booked (not booked yet)`),
    "Verifier: ALL CHECKS PASS",
  ].join("\n");

  it("substitutes the code, leg count and total odds into each of the twelve slip lines", () => {
    mkdirSync(join(root, ".tmp"), { recursive: true });
    writeFileSync(
      join(root, ".tmp", "booking_2026-10-12.json"),
      JSON.stringify({
        tickets: ELEVEN.map(([kind, name, n], i) => ({
          kind,
          label: `${name} (${n - 1})`,
          code: `CODE${String(i).padStart(2, "0")}`,
          totalOdds: 2.5 + i,
        })),
      }),
      "utf8"
    );
    const out = withBookingCodes(CAPTION11, "2026-10-12", root).split("\n");
    ELEVEN.forEach(([, name, n], i) => {
      const line = out.find((l) => l.includes(name));
      expect(line, name).toBe(
        `• ${name} (${n - 1}) — CODE${String(i).padStart(2, "0")} · @${(2.5 + i).toFixed(2)}`
      );
    });
    expect(out.at(-1)).toBe("Verifier: ALL CHECKS PASS");
  });

  it("a slip with no legs ('no qualifying legs today') has no ticket and keeps its line", () => {
    mkdirSync(join(root, ".tmp"), { recursive: true });
    writeFileSync(
      join(root, ".tmp", "booking_2026-10-12.json"),
      JSON.stringify({
        tickets: [{ kind: "ELITE", label: "Elite Gate (3)", code: "ABC123", totalOdds: 6.5 }],
      }),
      "utf8"
    );
    const cap = CAPTION11.replace(
      "• Morning kickoffs 10:00-14:00 UTC (2) — not booked (not booked yet)",
      "• Morning kickoffs 10:00-14:00 UTC (0) — no qualifying legs today"
    );
    const out = withBookingCodes(cap, "2026-10-12", root);
    expect(out).toContain("• Morning kickoffs 10:00-14:00 UTC (0) — no qualifying legs today");
    expect(out).toContain("• Elite Gate (3) — ABC123 · @6.50");
    // the others keep the pipeline's own text: no ticket, no invented code
    expect(out).toContain("• Random draw (11) — not booked (not booked yet)");
  });

  it("a ticket that failed to book says why, for a twelve-slip name too", () => {
    mkdirSync(join(root, ".tmp"), { recursive: true });
    writeFileSync(
      join(root, ".tmp", "booking_2026-10-12.json"),
      JSON.stringify({
        tickets: [
          {
            kind: "DC12",
            label: "Double Chance Home or Away (12)",
            code: null,
            error: "booking safety: 3 leg(s) dropped",
          },
        ],
      }),
      "utf8"
    );
    const out = withBookingCodes(CAPTION11, "2026-10-12", root);
    expect(out).toContain(
      "• Double Chance Home or Away (12) — not booked (booking safety: 3 leg(s) dropped)"
    );
  });
});

/** [§23, METHOD_VERSION 2026-10-15.1] The seven slips take their booked codes too. */
describe("withBookingCodes — the seven slips", () => {
  const SEVEN = [
    ["ELITE_BANKERS", "Elite / Bankers", "🏆", "E1"],
    ["TOP39", "Top best 39", "🎟", "T2"],
    ["BTTS_GG", "BTTS/GG", "⚽", "B3"],
    ["GOALS_ONLY", "Goals", "🔥", "G4"],
    ["CORNERS_OVER", "Corners", "🚩", "C5"],
    ["MORNING_KO", "Morning kickoffs", "🌅", "M6"],
    ["EVENING_KO", "Evening kickoffs", "🌙", "V7"],
  ] as const;
  const caption = (names: ReadonlyArray<string>): string =>
    [
      "ORACLE · Thu 15 Oct 2026 · 39 picks (max 39) · 20 value · 5 banker selection",
      ...SEVEN.map(
        ([, full, emoji], i) =>
          `${emoji} ${names[i] ?? full} (${i + 3}) — not booked (not booked yet)`
      ),
      "Verifier: ALL CHECKS PASS",
    ].join("\n");
  const tickets = SEVEN.map(([kind, full, , code], i) => ({
    kind,
    label: `${full} (${i + 3})`,
    code: `${code}CODE`,
    totalOdds: 10 + i,
  }));

  it("substitutes all seven booked codes, each on its own line, and stays within 1024 characters", () => {
    mkdirSync(join(root, ".tmp"), { recursive: true });
    writeFileSync(
      join(root, ".tmp", "booking_2026-10-15.json"),
      JSON.stringify({ tickets }),
      "utf8"
    );
    const out = withBookingCodes(caption([]), "2026-10-15", root);
    expect(out.length).toBeLessThanOrEqual(1024);
    for (const [, full, , code] of SEVEN) {
      const line = out.split("\n").find((l) => l.includes(`${code}CODE`));
      expect(line, full).toContain(full);
      expect(line).not.toContain("not booked");
    }
  });
});

describe("withBookingCodes — the seven slips, caption-only short names", () => {
  it("a caption that printed the short names (Top 39 / Morning / Evening) still takes the booked code", () => {
    mkdirSync(join(root, ".tmp"), { recursive: true });
    writeFileSync(
      join(root, ".tmp", "booking_2026-10-15.json"),
      JSON.stringify({
        tickets: [
          { kind: "TOP39", label: "Top best 39 (30)", code: "TOPCODE", totalOdds: 55.5 },
          { kind: "MORNING_KO", label: "Morning kickoffs (4)", code: "AMCODE", totalOdds: 7.2 },
          { kind: "EVENING_KO", label: "Evening kickoffs (9)", code: "PMCODE", totalOdds: 12.1 },
        ],
      }),
      "utf8"
    );
    const NL = String.fromCharCode(10);
    const cap = [
      "ORACLE · Thu 15 Oct 2026 · 39 picks (max 39)",
      "🎟 Top 39 (30) — not booked (not booked yet)",
      "🌅 Morning (4) — not booked (not booked yet)",
      "🌙 Evening (9) — not booked (not booked yet)",
    ].join(NL);
    const out = withBookingCodes(cap, "2026-10-15", root).split(NL);
    expect(out[1]).toContain("TOPCODE");
    expect(out[2]).toContain("AMCODE");
    expect(out[3]).toContain("PMCODE");
  });

  it("[2026-10-29] the 'Top 40' short name (deliveryCaption.CAPTION_SHORT_NAMES.TOP39) takes the booked 40-leg code", () => {
    mkdirSync(join(root, ".tmp"), { recursive: true });
    writeFileSync(
      join(root, ".tmp", "booking_2026-10-29.json"),
      JSON.stringify({
        tickets: [{ kind: "TOP39", label: "Top best 40 (40)", code: "TOP40CODE", totalOdds: 55.5 }],
      }),
      "utf8"
    );
    const NL = String.fromCharCode(10);
    const cap = [
      "ORACLE · Thu 29 Oct 2026 · 40 picks (max 40)",
      "🎟 Top 40 (40) — not booked (not booked yet)",
    ].join(NL);
    const out = withBookingCodes(cap, "2026-10-29", root).split(NL);
    expect(out[1]).toContain("TOP40CODE");
    expect(out[1]).not.toContain("not booked");
  });
});

/** [2026-10-21 Q1 stage 4 — visibility] The delivered artifact, verbatim
 *  (`.tmp/booking_2026-10-21.json`): six kinds booked, two held back by the
 *  method, three omissions. This is the card that shipped six codes and named
 *  NONE of the other five categories. */
const ARTIFACT_1021 = {
  date: "2026-10-21",
  mode: "slips",
  methodVersion: "2026-10-21.1",
  longShotsBooked: false,
  tickets: [
    {
      kind: "ELITE_BANKERS",
      label: "Elite / Bankers (9)",
      code: "UJN9TD",
      totalOdds: 14.207085555115624,
      booked: 9,
      unmatched: 0,
    },
    {
      kind: "TOP39",
      label: "Top best 39 (20)",
      code: "RU8P9N",
      totalOdds: 11509.147902762876,
      booked: 20,
      unmatched: 0,
    },
    {
      kind: "BTTS_GG",
      label: "BTTS/GG (3)",
      code: "G0SA5E",
      totalOdds: 4.951856,
      booked: 3,
      unmatched: 0,
    },
    {
      kind: "GOALS_ONLY",
      label: "Goals (8)",
      code: "SASEHN",
      totalOdds: 18.82343972350196,
      booked: 8,
      unmatched: 0,
    },
    {
      kind: "CORNERS_OVER",
      label: "Corners (3)",
      code: "MN9T6F",
      totalOdds: 2.184776,
      booked: 3,
      unmatched: 0,
    },
    {
      kind: "EVENING_KO",
      label: "Evening kickoffs (12)",
      code: "JZQV45",
      totalOdds: 377.4249640086154,
      booked: 12,
      unmatched: 0,
    },
    {
      kind: "HALVES",
      label: "Halves (6)",
      code: null,
      error: "the method sets book_by_default to false",
      booked: 0,
      unmatched: 0,
    },
    {
      kind: "RESULTS",
      label: "Results (5)",
      code: null,
      error: "the method sets book_by_default to false",
      booked: 0,
      unmatched: 0,
    },
  ],
  omissions: [
    "MORNING_KO: the method listed no qualifying legs today",
    "RANDOM_25: all 10 method legs were dropped (Under leg (owner rule 2 - never ships))",
  ],
};

/** Every kind of the day's delivery set (the seven §23.5 slips + the three §23.13
 *  themed ones), with the name the caption prints for it. */
const KIND_LABELS: ReadonlyArray<readonly [string, string]> = [
  ["ELITE_BANKERS", "Elite / Bankers"],
  ["TOP39", "Top best 40"],
  ["BTTS_GG", "BTTS/GG"],
  ["GOALS_ONLY", "Goals"],
  ["CORNERS_OVER", "Corners"],
  ["MORNING_KO", "Morning kickoffs"],
  ["EVENING_KO", "Evening kickoffs"],
  ["HALVES", "Halves"],
  ["RESULTS", "Defence & Results"],
  ["RANDOM_25", "Random 25"],
  ["LOWCONF", "Lower confidence"], // [2026-11-04 Q5] the eleventh kind
];
const KIND_NAMES: readonly string[] = KIND_LABELS.map(([, name]) => name);

/** No line may leak engine vocabulary to the owner. */
const expectPlain = (line: string): void => {
  expect(line.length).toBeLessThanOrEqual(SLIP_LINE_MAX_CHARS);
  expect(line).not.toMatch(/book_by_default/);
  expect(line).not.toMatch(/[a-z0-9]_[a-z0-9]/i);
  expect(line).not.toMatch(/[{}[\]"]/);
};

describe("slipKindLines — Core tickets (2026-10-28 D6)", () => {
  it("a TOP39_CORE ticket gets its own line and code, after TOP39; the old 'Top best 39' label still resolves", () => {
    const lines = slipKindLines({
      tickets: [
        { kind: "TOP39", label: "Top best 40 (Full) (30)", code: "FULL1", booked: 30 },
        { kind: "TOP39_CORE", label: "Top best 40 (Core) (12)", code: "CORE1", booked: 12 },
        { label: "Top best 39 (20)", code: "OLD1", booked: 20 },
      ],
    });
    const top = lines.filter((l) => l.kind.startsWith("TOP39"));
    expect(top.map((l) => l.kind)).toEqual(["TOP39", "TOP39_CORE"]);
    expect(top.find((l) => l.kind === "TOP39_CORE")?.code).toBe("CORE1");
    expect(top.find((l) => l.kind === "TOP39")?.name).toBe("Top best 40");
    // not mentioned ⇒ no Core line is invented
    expect(
      slipKindLines({ tickets: [{ kind: "TOP39", code: "X", booked: 3 }] }).map((l) => l.kind)
    ).not.toContain("TOP39_CORE");
  });
});

describe("slipKindLines — one plain-English line per slip kind", () => {
  it("mixed day: says what happened to all eleven kinds, in delivery order, once each", () => {
    const lines = slipKindLines(ARTIFACT_1021);
    expect(lines.map((l) => l.kind)).toEqual([
      "ELITE_BANKERS",
      "TOP39",
      "BTTS_GG",
      "GOALS_ONLY",
      "CORNERS_OVER",
      "MORNING_KO",
      "EVENING_KO",
      "HALVES",
      "RESULTS",
      "RANDOM_25",
      "LOWCONF",
    ]);
    const lineOf = (kind: string): string | undefined => lines.find((l) => l.kind === kind)?.line;
    // booked: code + leg count
    expect(lineOf("ELITE_BANKERS")).toBe("Elite / Bankers — booked · UJN9TD · 9 legs");
    expect(lineOf("EVENING_KO")).toBe("Evening kickoffs — booked · JZQV45 · 12 legs");
    // held back by the method
    expect(lineOf("HALVES")).toBe(
      "Halves — not booked: the method doesn't book this one by default"
    );
    // the three that used to vanish silently
    expect(lineOf("MORNING_KO")).toBe("Morning kickoffs — not booked: no qualifying legs today");
    expect(lineOf("RANDOM_25")).toBe(
      "Random 25 — not booked: all 10 legs were dropped — an Under leg never ships"
    );
    expect(lines.filter((l) => l.booked)).toHaveLength(6);
    // one line per kind, and every name appears exactly once
    expect(new Set(lines.map((l) => l.name)).size).toBe(lines.length);
    for (const l of lines) expectPlain(l.line);
  });

  it("is stable: the same artifact always produces the same lines", () => {
    expect(slipKindLines(ARTIFACT_1021)).toEqual(slipKindLines(ARTIFACT_1021));
  });

  it("all-booked day: every kind carries its code and leg count, nothing says 'not booked'", () => {
    const tickets = KIND_LABELS.map(([kind, label], i) => ({
      kind,
      label: `${label} (${i + 2})`,
      code: `CD${i}X`,
      booked: i + 2,
      unmatched: 0,
    }));
    const lines = slipKindLines({ tickets });
    expect(lines).toHaveLength(11);
    expect(lines.every((l) => l.booked && l.code)).toBe(true);
    expect(lines.some((l) => l.line.includes("not booked"))).toBe(false);
    expect(lines[0]?.line).toBe("Elite / Bankers — booked · CD0X · 2 legs");
    expect(lines[9]?.line).toBe("Random 25 — booked · CD9X · 11 legs");
    expect(lines[10]?.line).toBe("Lower confidence — booked · CD10X · 12 legs");
    for (const l of lines) expectPlain(l.line);
  });

  it("every kind omitted: eleven lines, each saying why nothing was booked", () => {
    const omissions = KIND_LABELS.map(
      ([kind]) => `${kind}: the method listed no qualifying legs today`
    );
    const lines = slipKindLines({ tickets: [], omissions });
    expect(lines).toHaveLength(11);
    expect(lines.every((l) => !l.booked && l.code === null)).toBe(true);
    for (const l of lines) {
      expect(l.line).toBe(`${l.name} — not booked: no qualifying legs today`);
      expectPlain(l.line);
    }
    expect(lines.map((l) => l.name)).toEqual(KIND_NAMES);
  });

  it("a kind named twice is one line, and the booked entry wins", () => {
    const lines = slipKindLines({
      tickets: [
        {
          kind: "HALVES",
          label: "Halves (6)",
          code: null,
          error: "the method sets book_by_default to false",
        },
        { kind: "HALVES", label: "Halves (6)", code: "ZZ9999", booked: 6 },
      ],
      omissions: ["HALVES: the method listed no qualifying legs today"],
    });
    const halves = lines.filter((l) => l.kind === "HALVES");
    expect(halves).toHaveLength(1);
    expect(halves[0]?.line).toBe("Halves — booked · ZZ9999 · 6 legs");
  });

  it("a kind the artifact says nothing about is stated, never left a mystery", () => {
    const lines = slipKindLines({
      tickets: [{ kind: "TOP39", label: "Top best 39 (20)", code: "RU8P9N", booked: 20 }],
    });
    expect(lines).toHaveLength(11);
    expect(lines.find((l) => l.kind === "RANDOM_25")?.line).toBe(
      "Random 25 — not booked: the method listed nothing for it today"
    );
    expect(lines.find((l) => l.kind === "TOP39")?.booked).toBe(true);
  });

  it("ignores a kind it does not know rather than inventing one", () => {
    expect(slipKindLines({ tickets: [{ label: "Something Else (2)", code: "ZZZ999" }] })).toEqual(
      []
    );
    expect(slipKindLines({ tickets: "nope", omissions: 42 })).toEqual([]);
  });
});

describe("plainReason", () => {
  it("says each real booking reason in plain English", () => {
    expect(plainReason("the method sets book_by_default to false")).toBe(
      "the method doesn't book this one by default"
    );
    expect(plainReason("the method listed no qualifying legs today")).toBe(
      "no qualifying legs today"
    );
    expect(
      plainReason("all 10 method legs were dropped (Under leg (owner rule 2 - never ships))")
    ).toBe("all 10 legs were dropped — an Under leg never ships");
    expect(plainReason("optional long shot - not booked")).toBe(
      "optional long shot, held back on purpose"
    );
    expect(plainReason("2 legs were dropped by booking safety")).toBe("2 legs were dropped");
    expect(plainReason("")).toBe("no reason was recorded");
    expect(plainReason(null)).toBe("no reason was recorded");
  });

  it("[2026-11-11] a wire failure is never reported as a mapping failure", () => {
    // The caption is what the owner acts on. On 2026-11-11 it said "not booked
    // (no picks could be mapped to SportyBet selections)" thirteen times while the
    // truth was a 4.5-minute DNS outage — a mapping bug hunt that could not succeed.
    for (const raw of [
      "booking unavailable - SportyBet unreachable (TypeError:ENOTFOUND)",
      "booking unavailable - SportyBet unreachable (EAI_AGAIN)",
      "fetch_failed:TypeError:UND_ERR_CONNECT_TIMEOUT",
      "network_down",
    ]) {
      expect(plainReason(raw), raw).toBe("network outage — SportyBet unreachable");
    }
    // A market verdict is still a market verdict.
    expect(plainReason("no picks could be mapped to SportyBet selections")).toBe(
      "no picks could be mapped to SportyBet selections"
    );
  });
});

describe("[2026-11-11] bookingCodeCensus — did the day ship any codes at all?", () => {
  const ticket = (kind: string, code: string | null, extra: Record<string, unknown> = {}) => ({
    kind,
    label: `${kind} (3)`,
    code,
    totalOdds: code ? 5 : 0,
    booked: code ? 3 : 0,
    unmatched: code ? 0 : 3,
    ...extra,
  });
  /** Exactly the 2026-11-11 artifact: one code, thirteen slips the DNS outage lost. */
  const outageDay = {
    tickets: [
      ticket("LOWCONF", "GU5252"),
      ticket("TOP39", null, {
        error: "booking unavailable - SportyBet unreachable (TypeError:ENOTFOUND)",
      }),
      ticket("BTTS_GG", null, {
        error: "booking unavailable - SportyBet unreachable (TypeError:ENOTFOUND)",
      }),
      ticket("HALVES", null, { error: "the method sets book_by_default to false" }),
      ticket("ACCA39", null, { optionalLongShot: true }),
    ],
  };

  it("counts the codes, the eligible slips and the held-back ones", () => {
    const c = bookingCodeCensus(outageDay);
    expect(c.issued).toBe(1);
    expect(c.issuedKinds).toEqual(["LOWCONF"]);
    expect(c.eligible).toBe(2); // TOP39 + BTTS_GG: HALVES is held back, ACCA39 optional
    expect(c.missingKinds).toEqual(["TOP39", "BTTS_GG"]);
    expect(c.networkDown).toBe(true);
    expect(c.allMissing).toBe(false);
  });

  it("flags the day that shipped NO codes while slips were due one", () => {
    const c = bookingCodeCensus({
      tickets: [ticket("TOP39", null, { error: "no picks could be mapped" })],
    });
    expect(c.allMissing).toBe(true);
    expect(c.networkDown).toBe(false);
  });

  it("never cries wolf on an empty artifact or a day of held-back slips", () => {
    expect(bookingCodeCensus({}).allMissing).toBe(false);
    expect(bookingCodeCensus({ tickets: [] }).allMissing).toBe(false);
    expect(
      bookingCodeCensus({ tickets: [ticket("HALVES", null, { error: "book_by_default false" })] })
        .allMissing
    ).toBe(false);
  });

  it("reads the day's artifact from disk and stays quiet when there is none", () => {
    const root = mkdtempSync(join(tmpdir(), "oracle-census-"));
    try {
      expect(readBookingCodeCensus("2026-11-11", root)).toBeNull();
      mkdirSync(join(root, ".tmp"), { recursive: true });
      writeFileSync(join(root, ".tmp", "booking_2026-11-11.json"), JSON.stringify(outageDay));
      expect(readBookingCodeCensus("2026-11-11", root)?.issued).toBe(1);
      writeFileSync(join(root, ".tmp", "booking_2026-11-11.json"), "{ not json");
      expect(readBookingCodeCensus("2026-11-11", root)).toBeNull();
    } finally {
      rmSync(root, { recursive: true, force: true });
    }
  });
});

const HEAD_1021 = "ORACLE · Wed 21 Oct 2026 · 39 picks (max 39) · 20 value · 5 banker selection";
const NOTE_RE = / — not booked: /;
const TRAILER_RE = /^(\d+) more categor(?:y|ies) not shown$/;

describe("withSlipKindNotes — the 1024-character cap", () => {
  const notes = slipKindLines(ARTIFACT_1021);
  const codes = notes.filter((n) => n.booked).map((n) => n.code ?? "");

  it("keeps every booked code when the cap forces the notes out, and counts them", () => {
    const bookedBlock = notes
      .filter((n) => n.booked)
      .map((n) => n.line)
      .join("\n");
    const tail = "\nVerifier: ALL CHECKS PASS";
    // Exactly enough room for the six booked lines and the trailer — not one
    // "not booked because" line more.
    const target = CAPTION_MAX_CHARS - bookedBlock.length - 41;
    const filler = "·".repeat(Math.max(1, target - HEAD_1021.length - tail.length - 1));
    const caption = `${HEAD_1021}\n${filler}${tail}`;
    expect(caption.length).toBe(target);

    const out = withSlipKindNotes(caption, notes);
    const lines = out.split("\n");
    expect(out.length).toBeLessThanOrEqual(CAPTION_MAX_CHARS);
    // the codes survive …
    for (const code of codes) expect(out).toContain(code);
    for (const l of notes.filter((n) => n.booked)) expect(out).toContain(l.line);
    // … the "not booked" notes are what went, and one line says how many
    expect(lines.filter((l) => NOTE_RE.test(l))).toHaveLength(0);
    expect(lines.at(-1)).toBe("5 more categories not shown"); // + Lower confidence (2026-11-04)
  });

  it("sheds the not-booked notes one at a time, last in delivery order first", () => {
    const caption = HEAD_1021;
    const full = withSlipKindNotes(caption, notes);
    expect(full.split("\n").filter((l) => NOTE_RE.test(l))).toHaveLength(5);
    expect(full).not.toMatch(/more categor/);
    const tight = withSlipKindNotes(caption, notes, full.length - 1);
    expect(tight.length).toBeLessThanOrEqual(full.length - 1);
    for (const code of codes) expect(tight).toContain(code);
    expect(tight.split("\n").filter((l) => NOTE_RE.test(l))).toHaveLength(4);
    expect(TRAILER_RE.exec(tight.split("\n").at(-1) ?? "")?.[1]).toBe("1");
  });

  it("does not repeat a kind the caption already speaks for, and applies once", () => {
    const caption = [HEAD_1021, "🌅 Morning kickoffs (0) — no qualifying legs today"].join("\n");
    const once = withSlipKindNotes(caption, notes);
    expect(once).not.toContain("Morning kickoffs — not booked");
    expect(once.split("\n").filter((l) => l.includes("Morning kickoffs"))).toHaveLength(1);
    // a second pass over the same caption adds nothing
    expect(withSlipKindNotes(once, notes)).toBe(once);
  });
});

const writeBookingFor = (payload: unknown, date: string): void => {
  mkdirSync(join(root, ".tmp"), { recursive: true });
  writeFileSync(join(root, ".tmp", `booking_${date}.json`), JSON.stringify(payload), "utf8");
};

describe("withBookingCodes — the categories that used to vanish", () => {
  /** The 2026-10-21 defect: the card named the six kinds that booked and said
   *  nothing at all about the other five categories. */
  const SILENT = [
    HEAD_1021,
    "🏆 Elite / Bankers (9) — not booked (not booked yet)",
    "🎟 Top best 39 (20) — not booked (not booked yet)",
    "⚽ BTTS/GG (3) — not booked (not booked yet)",
    "🔥 Goals (8) — not booked (not booked yet)",
    "🚩 Corners (3) — not booked (not booked yet)",
    "🌙 Evening kickoffs (12) — not booked (not booked yet)",
    "Verifier: ALL CHECKS PASS",
  ].join("\n");

  it("names every remaining category, one plain line each, right under the slips", () => {
    writeBookingFor(ARTIFACT_1021, "2026-10-21");
    const out = withBookingCodes(SILENT, "2026-10-21", root);
    const lines = out.split("\n");
    expect(out.length).toBeLessThanOrEqual(CAPTION_MAX_CHARS);
    // the booked codes are unchanged business
    expect(lines[1]).toBe("🏆 Elite / Bankers (9) — UJN9TD · @14.21");
    expect(lines[6]).toBe("🌙 Evening kickoffs (12) — JZQV45 · @377.42");
    // and the five silent categories now say what happened to them
    expect(lines.slice(7, 12)).toEqual([
      "Morning kickoffs — not booked: no qualifying legs today",
      "Halves — not booked: the method doesn't book this one by default",
      "Defence & Results — not booked: the method doesn't book this one by default",
      "Random 25 — not booked: all 10 legs were dropped — an Under leg never ships",
      "Lower confidence — not booked: the method listed nothing for it today", // 2026-11-04: the eleventh kind
    ]);
    expect(lines.slice(12).join("\n")).toBe("Verifier: ALL CHECKS PASS");
    // one line per category: no kind is named twice
    for (const name of KIND_NAMES) {
      expect(lines.filter((l) => l.startsWith(`${name} — `)).length, name).toBeLessThanOrEqual(1);
    }
  });

  it("stays inside the cap on a fat day, and the codes are what survives", () => {
    writeBookingFor(ARTIFACT_1021, "2026-10-21");
    // a caption already close to the limit: the notes must yield, never the codes
    const fat = [SILENT, ...Array.from({ length: 12 }, () => "·".repeat(50))].join("\n");
    expect(fat.length).toBeGreaterThan(CAPTION_MAX_CHARS - 620);
    const out = withBookingCodes(fat, "2026-10-21", root);
    expect(out.length).toBeLessThanOrEqual(CAPTION_MAX_CHARS);
    for (const code of ["UJN9TD", "RU8P9N", "G0SA5E", "SASEHN", "MN9T6F", "JZQV45"]) {
      expect(out).toContain(code);
    }
  });
});

/* ══ [2026-11-11] the cap is a promise about the CODES ═════════════════════════ */

describe("[2026-11-11] fitCodesUnderCap: shed prose, never a code", () => {
  const line = (name: string, rest: string): string => `X ${name} — ${rest}`;

  it("drops code-less slip lines and prints ONE trailer", () => {
    const codes = [
      line("Top 40 (32)", "HUU386 · @3053.87"),
      line("Halves (7)", "K63JYC · @7.75"),
      line("Def & Results (16)", "VZFDHR · @29.02"),
    ];
    const blanks = Array.from({ length: 14 }, (_, i) =>
      line(`Core ${i} (10)`, "not booked (no bookable legs left (10 dropped by booking safety))")
    );
    const text = [...codes, ...blanks].join("\n");
    expect(text.length).toBeGreaterThan(CAPTION_MAX_CHARS);
    const out = fitCodesUnderCap(text);
    expect(out.length).toBeLessThanOrEqual(CAPTION_MAX_CHARS);
    for (const code of ["HUU386", "K63JYC", "VZFDHR"]) expect(out).toContain(code);
    expect(out.match(/more categor/gi) ?? []).toHaveLength(1);
  });

  it("returns the caption untouched when there is nothing to shed", () => {
    const codesOnly = Array.from({ length: 60 }, (_, i) =>
      line(`Slip ${i} (9)`, `CODE${i} · @9.99`)
    ).join("\n");
    expect(codesOnly.length).toBeGreaterThan(CAPTION_MAX_CHARS);
    expect(fitCodesUnderCap(codesOnly)).toBe(codesOnly);
  });

  it("never grows a caption that already fits", () => {
    const short = line("Top 40 (32)", "HUU386 · @3053.87");
    expect(fitCodesUnderCap(short)).toBe(short);
  });
});

describe("[2026-11-11] every booked code reaches the caption (the 11-11 card)", () => {
  const TICKET = (
    kind: string,
    label: string,
    code: string | null,
    legs: number,
    extra: Record<string, unknown> = {}
  ) => ({
    kind,
    label,
    code,
    loadUrl: code ? `https://www.sportybet.com/ng/?shareCode=${code}` : null,
    totalOdds: code ? 12.5 : 0,
    legCount: legs,
    booked: code ? legs : 0,
    unmatched: code ? 0 : legs,
    legs: [],
    ...extra,
  });

  /** The day as it shipped: 8 codes, and six Core slips whose legs all failed
   *  booking safety (they are "not booked", not "network outage"). */
  const ARTIFACT = {
    date: "2026-11-11",
    tickets: [
      TICKET("TOP39", "Top best 40 (Full) (32)", "HUU386", 32),
      TICKET("TOP39_CORE", "Top best 40 (Core) (10)", null, 10, {
        error: "no bookable legs left (10 dropped by booking safety)",
      }),
      TICKET("CORNERS_OVER", "Corners (2)", "VM79SM", 2),
      TICKET("MORNING_KO", "Morning kickoffs (Full) (16)", "UBK5HY", 16),
      TICKET("MORNING_KO_CORE", "Morning kickoffs (Core) (8)", null, 8, {
        error: "no bookable legs left (8 dropped by booking safety)",
      }),
      TICKET("EVENING_KO", "Evening kickoffs (Full) (16)", "JHFTYT", 16),
      TICKET("EVENING_KO_CORE", "Evening kickoffs (Core) (7)", null, 7, {
        error: "no bookable legs left (7 dropped by booking safety)",
      }),
      TICKET("HALVES", "Halves (Full) (7)", "K63JYC", 7),
      TICKET("HALVES_CORE", "Halves (Core) (4)", null, 4, {
        error: "no bookable legs left (4 dropped by booking safety)",
      }),
      TICKET("RESULTS", "Defence & Results (Full) (16)", "VZFDHR", 16),
      TICKET("RESULTS_CORE", "Defence & Results (Core) (7)", null, 7, {
        error: "no bookable legs left (7 dropped by booking safety)",
      }),
      TICKET("RANDOM_25", "Random 25 (Full) (25)", "YLSZY8", 25),
      TICKET("RANDOM_25_CORE", "Random 25 (Core) (10)", null, 10, {
        error: "no bookable legs left (10 dropped by booking safety)",
      }),
      TICKET("LOWCONF", "Lower confidence (18)", "GU5252", 18),
    ],
    omissions: [],
  };

  /** The caption the renderer builds from the board — short names, as it does on a
   *  day this big ("Def & Results" is `deliveryCaption.CAPTION_SHORT_NAMES.RESULTS`). */
  const CAPTION = [
    "ORACLE · Wed 11 Nov 2026 · 32 picks (max 40) · 32 value · 0 banker selection",
    "⚠ Lower conf. (18) — not booked (not booked yet)",
    "• Top best 40 (Core) (10) — not booked (not booked yet)",
    "• Morning kickoffs (Core) (8) — not booked (not booked yet)",
    "• Evening kickoffs (Core) (7) — not booked (not booked yet)",
    "• Halves (Core) (4) — not booked (not booked yet)",
    "• Defence & Results (Core) (7) — not booked (not booked yet)",
    "• Random 25 (Core) (10) — not booked (not booked yet)",
    "🏆 Elite / Bankers (0) — no qualifying legs today",
    "🎟 Top 40 (32) — not booked (not booked yet)",
    "⚽ BTTS/GG (0) — no qualifying legs today",
    "🔥 Goals (0) — no qualifying legs today",
    "🚩 Corners (2) — not booked (not booked yet)",
    "🌅 Morning (16) — not booked (not booked yet)",
    "🌙 Evening (16) — not booked (not booked yet)",
    "⏱ Halves (7) — not booked (not booked yet)",
    "🏁 Def & Results (16) — not booked (not booked yet)",
    "🎲 Random 25 (25) — not booked (not booked yet)",
    "Verifier: Sonnet review unavailable · old second-engine cross-check off",
    "⭐ Best value: Sheffield Wednesday v Accrington Stanley — Away @1.57 (EV -0.8%)",
  ].join("\n");

  it("carries all eight codes inside 1024 characters", () => {
    writeBookingFor(ARTIFACT, "2026-11-11");
    expect(CAPTION.length).toBeGreaterThan(CAPTION_MAX_CHARS); // the real day overflowed
    const out = withBookingCodes(CAPTION, "2026-11-11", root);
    expect(out.length).toBeLessThanOrEqual(CAPTION_MAX_CHARS);
    for (const code of [
      "GU5252",
      "HUU386",
      "VM79SM",
      "UBK5HY",
      "JHFTYT",
      "K63JYC",
      "VZFDHR",
      "YLSZY8",
    ]) {
      expect(out, code).toContain(code);
    }
    // the one slip whose code the short-name table used to lose
    expect(out).toMatch(/Def & Results \(16\) — VZFDHR/);
    // one trailer, and it counts the code-less lines that were hidden
    expect(out.match(/more categor/gi) ?? []).toHaveLength(1);
  });

  it("a short name the table does not know cannot lose a code silently", () => {
    // Defence & Results' short name is "Def & Results"; the alias table maps it.
    // If that entry ever disappears this fails, which is the point.
    writeBookingFor(
      { date: "2026-11-11", tickets: [TICKET("RESULTS", "Defence & Results (16)", "VZFDHR", 16)] },
      "2026-11-11"
    );
    const out = withBookingCodes(
      "X 🏁 Def & Results (16) — not booked (not booked yet)",
      "2026-11-11",
      root
    );
    expect(out).toContain("VZFDHR");
  });
});

describe("[v6 phase 1] a derived TOP39_TOP5 ticket", () => {
  const TICKETS = [
    { kind: "TOP39", label: "Top best 40 (40)", code: "FULL40", booked: 40 },
    // the label is the method's meta label plus the booked leg count
    { kind: "TOP39_TOP5", label: "Top best 40 (Top 5) (5)", code: "TOP5CD", booked: 5 },
  ];

  it("keeps its own line, named from the meta label, right after its base kind", () => {
    const lines = slipKindLines({ tickets: TICKETS });
    expect(lines.map((l) => l.kind).slice(1, 3)).toEqual(["TOP39", "TOP39_TOP5"]);
    expect(lines.find((l) => l.kind === "TOP39_TOP5")?.line).toBe(
      "Top best 40 (Top 5) — booked · TOP5CD · 5 legs"
    );
    // an omission of the rung alone is still named, from the suffix
    const omitted = slipKindLines({
      omissions: ["TOP39_TOP5: the method listed no qualifying legs today"],
    });
    expect(omitted.find((l) => l.kind === "TOP39_TOP5")?.line).toBe(
      "Top best 40 (Top 5) — not booked: no qualifying legs today"
    );
  });

  it("takes its booked code into the caption line, and is never repeated as a note", () => {
    writeBookingFor({ tickets: TICKETS }, "2026-11-11");
    const cap = [
      "ORACLE · Wed 11 Nov 2026 · 40 picks (max 40)",
      "🎟 Top best 40 (40) — not booked (not booked yet)",
      "🎟 Top best 40 (Top 5) (5) — not booked (not booked yet)",
      "Verifier: ALL CHECKS PASS",
    ].join("\n");
    const lines = withBookingCodes(cap, "2026-11-11", root).split("\n");
    expect(lines[1]).toBe("🎟 Top best 40 (40) — FULL40");
    expect(lines[2]).toBe("🎟 Top best 40 (Top 5) (5) — TOP5CD");
    expect(lines.filter((l) => l.includes("Top best 40 (Top 5)"))).toHaveLength(1);
  });

  it("gets a note line when the caption has none for it", () => {
    const notes = slipKindLines({ tickets: TICKETS });
    const out = withSlipKindNotes("ORACLE · Wed 11 Nov 2026", notes);
    expect(out).toContain("Top best 40 (Top 5) — booked · TOP5CD · 5 legs");
  });
});
