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
});
