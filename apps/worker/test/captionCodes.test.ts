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
import { mkdirSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { withBookingCodes } from "../src/captionCodes.js";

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
});
