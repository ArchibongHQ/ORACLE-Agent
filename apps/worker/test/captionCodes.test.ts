/** [2026-10-02 — ORACLE overhaul B3] Merging booked codes into the caption.
 *
 *  The pipeline builds the caption BEFORE booking runs, so every slip line reads
 *  "— not booked". Booking then writes `.tmp/booking_{date}.json`. These tests
 *  cover the substitution and, more importantly, the failure modes: a missing or
 *  malformed artifact must leave the caption intact rather than dropping codes.
 */
import { existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { withBookingCodes } from "../src/captionCodes.js";

let root: string;
const CAPTION = [
  "ORACLE · Fri 2 Oct 2026 · 14 picks (max 39) · 9 value · 4 banker · 1 AH-pivot",
  "🎟 Full Board (14) — not booked (not booked yet)",
  "⚽ Goals Only (6) — not booked (not booked yet)",
  "🛡 DC Only (3) — not booked (not booked yet)",
  "🎯 ACCA Builder (5) — not booked (not booked yet)",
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
  it("substitutes every booked code with its odds", () => {
    writeBooking({
      tickets: [
        { kind: "full-board", label: "Full Board (14)", code: "ABC123", totalOdds: 38.4 },
        { kind: "goals-only", label: "Goals Only (6)", code: "DEF456", totalOdds: 4.1 },
        { kind: "dc-only", label: "DC Only (3)", code: "GHI789", totalOdds: 2.05 },
        {
          kind: "acca-builder",
          label: "ACCA Builder (5)",
          code: "JKL012",
          totalOdds: 7.92,
          hitProbModel: 0.31,
        },
      ],
    });
    const out = withBookingCodes(CAPTION, "2026-10-02", root);
    expect(out).toContain("Full Board (14) — ABC123 · @38.40");
    expect(out).toContain("Goals Only (6) — DEF456 · @4.10");
    expect(out).toContain("DC Only (3) — GHI789 · @2.05");
    expect(out).toContain("ACCA Builder (5) — JKL012 · @7.92 · model hit ≈ 31%");
    // Non-slip lines are untouched.
    expect(out).toContain("⭐ Best value: Eldense v Oviedo");
    expect(out).toContain("Data: xg 172/224");
  });

  it("substitutes the 5th (Supported) code too, and the caption stays <= 1024 chars", () => {
    const caption = [CAPTION, "🧩 Supported (3) — not booked (not booked yet)"].join("\n");
    writeBooking({
      tickets: [
        { kind: "full-board", label: "Full Board (14)", code: "ABC123", totalOdds: 38.4 },
        { kind: "supported", label: "Supported (3)", code: "SUP789", totalOdds: 5.5 },
      ],
    });
    const out = withBookingCodes(caption, "2026-10-02", root);
    expect(out).toContain("🧩 Supported (3) — SUP789 · @5.50");
    expect(out).toContain("Full Board (14) — ABC123 · @38.40");
    expect(out.length).toBeLessThanOrEqual(1024);
  });

  it("keeps an unbooked Supported ticket 'not booked' with the booking step's reason", () => {
    const caption = [CAPTION, "🧩 Supported (3) — not booked (not booked yet)"].join("\n");
    writeBooking({
      tickets: [
        { kind: "supported", label: "Supported (3)", code: null, error: "no code returned" },
      ],
    });
    expect(withBookingCodes(caption, "2026-10-02", root)).toContain(
      "🧩 Supported (3) — not booked (no code returned)"
    );
  });

  it("keeps a failed ticket unbooked with the BOOKING step's reason", () => {
    writeBooking({
      tickets: [
        { kind: "full-board", label: "Full Board (14)", code: "ABC123", totalOdds: 38.4 },
        {
          kind: "dc-only",
          label: "DC Only (3)",
          code: null,
          error: "2 leg(s) on banned events — never booked",
        },
      ],
    });
    const out = withBookingCodes(CAPTION, "2026-10-02", root);
    expect(out).toContain("DC Only (3) — not booked (2 leg(s) on banned events — never booked)");
    expect(out).toContain("Full Board (14) — ABC123");
  });

  it("reports 0-of-N matched when a ticket has no stated error", () => {
    writeBooking({
      tickets: [
        { kind: "acca-builder", label: "ACCA Builder (5)", code: null, booked: 0, unmatched: 5 },
      ],
    });
    const out = withBookingCodes(CAPTION, "2026-10-02", root);
    expect(out).toContain("ACCA Builder (5) — not booked (0 of 5 legs matched)");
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

  it("leaves a slip line alone when the artifact has no matching label", () => {
    writeBooking({ tickets: [{ label: "Something Else (2)", code: "ZZZ999" }] });
    expect(withBookingCodes(CAPTION, "2026-10-02", root)).toBe(CAPTION);
  });
});
